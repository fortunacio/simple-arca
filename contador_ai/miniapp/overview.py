"""Vista de lectura. Nunca serializar snapshots completos, respuestas SOAP ni credenciales."""
from datetime import date, timedelta
from decimal import Decimal

from ..health import SOURCE_POLICIES, SourceCondition, render_health_brief, source_health
from ..identity import mask_cuit
from ..monotributo import add_months, next_recategorization, projected_category, projection_window
from ..service import category_letter, format_period, month_keys_between


def pick(row, names):
    return {k: row[k] for k in names.split() if k in row.keys()}


def billing(service, chat, cuit, profile, snapshot, fresh):
    today = service.today
    first = today.replace(day=1)
    month = first.isoformat()[:7]
    current = {}
    with service.db.connect() as db:
        rows = db.execute(
            """SELECT total, exchange_rate FROM invoices
               WHERE chat_id=? AND emitter_cuit=? AND issue_date BETWEEN ? AND ?""",
            (chat, cuit, first.isoformat(), today.isoformat()),
        ).fetchall()
    if rows:
        current[month] = sum(Decimal(r["total"]) * Decimal(r["exchange_rate"]) for r in rows)
    amounts = {x["period"]: Decimal(str(x["total"])) for x in snapshot.get("monthly_totals", [])}
    if not amounts:
        for inv in snapshot.get("invoices", []):
            key = inv["issued_at"][:7]
            amounts[key] = amounts.get(key, 0) + Decimal(str(inv["net_total_pesos"]))
    complete = set(snapshot.get("complete_months", amounts))
    if snapshot.get("history_complete") and snapshot.get("window_from") and snapshot.get("window_to"):
        complete.update(month_keys_between(date.fromisoformat(snapshot["window_from"]),
                                          date.fromisoformat(snapshot["window_to"])))
    for key in complete:
        amounts.setdefault(key, Decimal(0))
    periods = month_keys_between(add_months(first, -11), today)
    chart = {p: amounts.get(p) if p != month else current.get(month) for p in periods}
    values = [v for v in chart.values() if v is not None]
    total = sum(values, Decimal(0))
    review = next_recategorization(today)
    start, end = projection_window(review)
    closed = month_keys_between(start, min(end, first - timedelta(days=1)))
    missing = sorted(set(closed) - complete)
    forecast = dict(review=review, start=start, end=end, missing=missing, remaining=12-len(closed))
    if closed and not missing and fresh:
        accumulated = sum(amounts[p] for p in closed)
        estimate = accumulated * 12 / len(closed)
        forecast.update(accumulated=accumulated, average=accumulated / len(closed), estimate=estimate)
        if service.category_limits_provider:
            try:
                limits = service.category_limits_provider(today)
            except Exception:
                limits = None
            if limits:
                forecast.update(category=projected_category(estimate, limits) or "Supera el tope",
                                effective=limits.effective_from, cached=limits.verification_pending)
    category = next((c for c in profile.get("categories", [])
                     if str(c.get("status", "")).upper() in ("ACTIVO", "")), {})
    name = category.get("description") or category.get("category_id")
    return dict(months=chart, total=total if values else None, count=len(values),
                average=total/len(values) if values else None, forecast=forecast,
                category=category_letter(name) or name, since=format_period(category.get("period")))


def payment_row(row):
    if not row:
        return None
    data = pick(row, "id period status network_id network_name payment_date obligation_due_date "
                     "principal interest total vep_number vep_expires_on version changed")
    data["pdf"] = bool(row["has_pdf"] and not row["last_error"] and row["status"] in ("GENERATED", "PAID", "EXPIRED"))
    data["failed"] = bool(row["last_error"])
    if not data["pdf"] and data["status"] == "GENERATED":
        data["vep_expires_on"] = None
    if data["status"] == "UNKNOWN":
        data.pop("vep_number", None)
    if "siat_quote_action" in str(row["last_error"]):
        data["stage"] = "siat_quote_action"
    return data


def payment_jobs(db, chat, cuit):
    with db.connect() as con:
        rows = con.execute(
            """SELECT id,period,status,network_id,network_name,payment_date,obligation_due_date,
                      principal,interest,total,vep_number,vep_expires_on,last_error,
                      official_pdf IS NOT NULL AS has_pdf,
                      (SELECT MAX(e.id) FROM iibb_payment_events e WHERE e.draft_id=d.id) AS version,
                      (SELECT e.event_type='QUOTE_CHANGED' FROM iibb_payment_events e
                       WHERE e.draft_id=d.id ORDER BY e.id DESC LIMIT 1) AS changed
               FROM iibb_payment_drafts d WHERE chat_id=? AND represented_cuit=?
               AND status!='CANCELLED' ORDER BY rowid DESC LIMIT 50""", (chat, cuit)
        ).fetchall()
    return [payment_row(r) for r in rows]


def observations(client, user):
    service = client.service
    chat = user["id"]
    identity = service.db.get_tax_identity(chat)
    connected = bool(identity and identity["status"] == "VERIFIED")
    info = dict(today=service.today, name=user.get("first_name") or "", connected=connected,
                pending=bool(identity and not connected), setup=bool(service.arca_enrollment_base_url),
                reminders=bool(client.notification_monitor), sources={})
    snapshots = {}
    for key, policy in SOURCE_POLICIES.items():
        if key not in service.live_synchronizers:
            continue
        health = source_health(service.db, chat, key, service.now)
        snapshot = health.snapshot
        ok = health.condition == SourceCondition.HEALTHY and snapshot.is_fresh
        info["sources"][key] = dict(
            name=policy.label, ok=ok, condition=health.condition.value, action=health.action.value,
            text=render_health_brief(health).replace("/estado", "Estado de las fuentes").replace("/resumen", "Cuenta"),
            attempt=health.last_attempt_at, fetched=snapshot.fetched_at,
            fresh=snapshot.is_fresh, next=(health.last_attempt_at + policy.refresh_interval
                                          if health.last_attempt_at else None),
        )
        if connected and snapshot.payload:
            snapshots[key] = snapshot.payload
    if not connected:
        return info
    cuit = identity["represented_cuit"]
    ib = client.invoice_bot
    pb = client.iibb_payment_bot
    sources = info["sources"]
    def healthy(key):
        return sources.get(key, {}).get("ok", False)

    info.update(cuit=mask_cuit(cuit), emit=bool(ib and chat in ib.emission_chat_ids),
                pos=ib.gateway.point_of_sale if ib else None,
                pay=bool(pb and pb._authorized(chat)), invoices=bool(ib),
                portal=service.db.portal_access_matches(chat, cuit))
    info["billing"] = billing(service, chat, cuit, snapshots.get("ARCA_PROFILE", {}),
                              snapshots.get("ARCA_INVOICES", {}), healthy("ARCA_INVOICES"))
    info["messages"] = [pick(m, "subject publisher published_at has_attachment")
                        for m in snapshots.get("ARCA_DFE", {}).get("communications", [])]
    cc = snapshots.get("ARCA_CCMA", {})
    mono = pick(cc, "debtor_total creditor_total calculated_on latest_payment_date latest_payment_total")
    mono["obligations"] = [pick(x, "period due_date balance principal principal_outstanding interest status")
                           for x in cc.get("obligations", [])]
    if cc:
        mono["overdue"], mono["processing"] = service._ccma_balance_buckets(cc)
        mono["timeline"] = service._ccma_balance_timeline(chat, cc)
    mono["pending"] = service._confirmed_payment_pending(chat)
    info["mono"] = mono
    seti = snapshots.get("ARCA_SETI", {})
    info["payments"] = [pick(p, "number amount status paid_on tax_type tax_period is_consolidated is_sub_vep description")
                        for p in seti.get("veps", [])]
    info["reconciliation"] = pick(seti.get("ccma_reconciliation", {}),
                                  "status matched_veps paid_veps unmatched_veps")
    sf = snapshots.get("SANTA_FE_IIBB", {})
    provincial = pick(sf, "category status regime monthly_amount adhesion_date")
    provincial["account"] = "•••••" + str(sf["account"])[-3:] if sf.get("account") else None
    registry = sf.get("vepai") or {}
    provincial["payments"] = [pick(p, "period paid_on amount payment_total")
                              for p in registry.get("payments") or sf.get("payments", [])]
    paid = service._paid_iibb_periods(chat)
    paid.update(p["period"] for p in provincial["payments"] if p.get("period"))
    jobs = payment_jobs(service.db, chat, cuit)
    paid.update(j["period"] for j in jobs if j["status"] == "PAID")
    for job in jobs:
        # Un pago por otro medio cubre el período sin probar qué VEP se usó.
        job["period_paid"] = job["period"] in paid
    rec = registry.get("reconciliation") or {}
    provincial["missing"] = sorted(set(rec.get("missing_periods", [])) - paid)
    provincial["complete"] = rec.get("status") in ("COMPLETE", "MISSING") and not provincial["missing"]
    due = sf.get("next_obligation") or {}
    if due.get("period") and due["period"] not in paid:
        provincial["due"] = pick(due, "period due_date amount overdue")
    provincial["jobs"] = []
    seen = set()
    for job in jobs:
        if job["status"] == "ERROR" and (job["period_paid"] or job["period"] in seen):
            continue
        provincial["jobs"].append(job)
        seen.add(job["period"])
    info["sf"] = provincial
    agenda = [dict(due_date=d, tax=t, period=p, amount=a)
              for d, t, p, a in service._next_payment_items(chat)
              if t == "Monotributo" or p not in paid]
    for q in sf.get("period_quotes", []) if healthy("SANTA_FE_IIBB") else []:
        if q.get("period") and q["period"] not in paid | {due.get("period")}:
            agenda.append(dict(tax="Ingresos Brutos", **pick(q, "period due_date amount")))
    info["agenda"] = sorted(agenda, key=lambda item: item.get("due_date") or "")
    return info
