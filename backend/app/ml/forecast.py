"""Monthly cash-outflow forecasting with a moving-average baseline and linear regression,
compared by rolling-origin backtest. Refuses to forecast on too little history."""
import math
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal

import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Forecast, Invoice, InvoiceStatus, Payment

MIN_MONTHS = 6
MA_WINDOW = 3


def _month_key(d: date) -> str:
    return f"{d.year:04d}-{d.month:02d}"


def _add_months(ym: str, n: int) -> str:
    y, m = map(int, ym.split("-"))
    m += n
    y += (m - 1) // 12
    m = (m - 1) % 12 + 1
    return f"{y:04d}-{m:02d}"


def monthly_series(db: Session, org_id) -> list[tuple[str, float]]:
    rows = db.execute(select(Invoice.invoice_date, Invoice.total).where(Invoice.organization_id == org_id, Invoice.status == InvoiceStatus.confirmed,
                                                                        Invoice.invoice_date.isnot(None), Invoice.total.isnot(None))).all()
    agg: dict[str, float] = defaultdict(float)
    for d, t in rows:
        agg[_month_key(d)] += float(t)
    if not agg:
        return []
    keys = sorted(agg)
    cur = _month_key(date.today())
    out, k = [], keys[0]
    while k < cur:  # complete months only; the current month is partial
        out.append((k, agg.get(k, 0.0)))
        k = _add_months(k, 1)
    return out


def _ma(y: list[float]) -> float:
    return float(np.mean(y[-MA_WINDOW:]))


def _lr(y: list[float]) -> tuple[float, float]:
    t = np.arange(len(y))
    slope, intercept = np.polyfit(t, y, 1)
    return float(max(intercept + slope * len(y), 0.0)), float(slope)


def build_forecast(db: Session, org_id, horizon: int = 3) -> dict:
    series = monthly_series(db, org_id)
    upcoming = _upcoming(db, org_id)
    history = [{"period": p, "amount": round(v, 2)} for p, v in series]
    if len(series) < MIN_MONTHS:
        return {"status": "insufficient_data", "months_available": len(series), "months_required": MIN_MONTHS, "history": history,
                "upcoming_payables": upcoming,
                "message": f"Forecasting needs at least {MIN_MONTHS} complete months of confirmed invoices; {len(series)} available. "
                           "Known upcoming payables are shown instead."}
    y = [v for _, v in series]
    # Rolling-origin backtest: predict month i from months < i
    start = max(MA_WINDOW, len(y) - 6)
    err_ma, err_lr = [], []
    for i in range(start, len(y)):
        err_ma.append(y[i] - _ma(y[:i]))
        err_lr.append(y[i] - _lr(y[:i])[0])
    mae = lambda e: float(np.mean(np.abs(e)))
    rmse = lambda e: float(math.sqrt(np.mean(np.square(e))))
    metrics = {"moving_average": {"mae": round(mae(err_ma), 2), "rmse": round(rmse(err_ma), 2)},
               "linear_regression": {"mae": round(mae(err_lr), 2), "rmse": round(rmse(err_lr), 2)}, "backtest_months": len(err_ma)}
    method = "linear_regression" if metrics["linear_regression"]["mae"] < metrics["moving_average"]["mae"] else "moving_average"
    resid = np.array(err_lr if method == "linear_regression" else err_ma)
    sd = float(np.std(resid, ddof=1)) if len(resid) > 1 else float(np.std(y))
    preds, yy = [], list(y)
    last = series[-1][0]
    db.query(Forecast).filter(Forecast.organization_id == org_id).delete()
    for h in range(1, horizon + 1):
        p = _lr(yy)[0] if method == "linear_regression" else _ma(yy)
        width = 1.28 * sd * math.sqrt(h)  # ~80% interval, widening with horizon
        period = _add_months(last, h)
        lo, hi = max(p - width, 0.0), p + width
        preds.append({"period": period, "predicted_amount": round(p, 2), "lower_bound": round(lo, 2), "upper_bound": round(hi, 2)})
        db.add(Forecast(organization_id=org_id, period=period, method=method, predicted_amount=Decimal(str(round(p, 2))),
                        lower_bound=Decimal(str(round(lo, 2))), upper_bound=Decimal(str(round(hi, 2)))))
        yy.append(p)
    slope = _lr(y)[1]
    explanation = (f"Based on {len(y)} months of confirmed invoices. {method.replace('_', ' ').title()} had the lower backtest error "
                   f"(MAE ₹{metrics[method]['mae']:,.0f} vs ₹{metrics['moving_average' if method != 'moving_average' else 'linear_regression']['mae']:,.0f}). "
                   f"Monthly spend trend: {'+' if slope >= 0 else '−'}₹{abs(slope):,.0f} per month. Bands are an ~80% range, not a guarantee.")
    return {"status": "ok", "method": method, "history": history, "forecast": preds, "metrics": metrics, "upcoming_payables": upcoming,
            "explanation": explanation, "is_estimate": True}


def _upcoming(db: Session, org_id) -> dict:
    today = date.today()
    rows = db.execute(select(Payment.due_date, Payment.amount, Payment.amount_paid).where(Payment.organization_id == org_id,
                                                                                          Payment.status != "paid")).all()
    buckets = {"overdue": 0.0, "next_30_days": 0.0, "days_31_60": 0.0, "days_61_90": 0.0}
    for due, amt, paid in rows:
        rem = float(amt - paid)
        if due is None or due < today:
            buckets["overdue"] += rem
        elif due <= today + timedelta(days=30):
            buckets["next_30_days"] += rem
        elif due <= today + timedelta(days=60):
            buckets["days_31_60"] += rem
        elif due <= today + timedelta(days=90):
            buckets["days_61_90"] += rem
    return {k: round(v, 2) for k, v in buckets.items()}
