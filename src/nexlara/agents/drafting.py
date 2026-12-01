"""Deterministic quote-draft construction from UI input (+ D365 defaults).

The agents call these functions as tools; the arithmetic (prices, ACV, phasing) is never done by the LLM.
"""
from __future__ import annotations

from datetime import date, timedelta

from pydantic import BaseModel, Field

from nexlara.data.repo import D365Repository
from nexlara.models import Attestations, BomLine, QuoteDraft, deal_type_for
from nexlara.rules.fixer import add_years

# CPQ behaviour we emulate: AI capacity units are auto-attached to larger new-business deals.
AUTO_ATTACH_SKU = "NX-AI-CAP-STD"
AUTO_ATTACH_QTY = 50_000
AUTO_ATTACH_MIN_ACV = 100_000


class LineRequest(BaseModel):
    sku_id: str
    quantity: float = 1
    discount_pct: float | None = None  # default: pre-approved band if catalogue-eligible, else 0
    net_price: float | None = None


class DraftRequest(BaseModel):
    """Everything the AE/CRE can enter in the UI. Empty fields are filled from D365 or inferred."""
    opp_id: str | None = None
    account_name: str | None = None
    segment: str | None = None
    geography: str | None = None
    deal_motion: str | None = None
    currency: str = "EUR"
    contract_start: date | None = None
    term_years: int | None = None
    close_date: date | None = None
    license_model: str = "Subscription"
    mcca_status: str = "Not Signed"
    t_and_c_type: str = "Standard"
    ramp_pct: list[float] = Field(default_factory=list)
    lines: list[LineRequest] = Field(default_factory=list)
    preload_existing_bom: bool = True
    emulate_cpq_auto_attach: bool = True
    request_text: str = ""  # natural-language request for the agent
    submission_notes: str = ""
    customer_contact: str = ""
    attestations: Attestations = Field(default_factory=Attestations)


def years_of(q: QuoteDraft) -> int:
    return max(int(round(q.contract_years or 1)), 1)


def normalise_ramp(ramp: list[float], years: int) -> list[float]:
    r = [float(x) for x in (ramp or [])][:years]
    return r + [100.0] * (years - len(r))


def price_line(line: BomLine, ramp: list[float]) -> BomLine:
    annual = line.quantity * line.net_price
    return line.model_copy(update={"year1_acv": round(annual * ramp[0] / 100, 2),
                                   "total_acv": round(annual * sum(ramp) / 100, 2)})


def recompute(q: QuoteDraft) -> QuoteDraft:
    """Re-derive line values from quantity x net price x ramp (used after every edit)."""
    ramp = normalise_ramp(q.ramp_pct, years_of(q))
    q = q.model_copy(deep=True)
    q.ramp_pct = ramp
    q.lines = [price_line(l, ramp) for l in q.lines]
    return q


def make_line(repo: D365Repository, line_id: str, sku_id: str, quantity: float, discount_pct: float | None = None,
              net_price: float | None = None, source: str = "user", auto: bool = False) -> BomLine:
    s = repo.get_sku(sku_id)
    if s is None:
        raise ValueError(f"Unknown SKU {sku_id}")
    cat = repo.catalogue_dict()[sku_id]
    list_price, lep = float(s["list_price_eur"]), float(s["lep_eur"])
    if net_price is None:
        if discount_pct is None:
            discount_pct = float(cat["pre_approved_discount_band_pct"]) if cat["pre_approved_config_eligible"] and \
                cat.get("pre_approved_discount_band_pct") is not None else 0.0
        net_price = list_price * (1 - discount_pct / 100)
    disc = (1 - net_price / list_price) * 100 if list_price else 0
    lifecycle = s.get("product_lifecycle_status") or "Active"
    if lifecycle not in ("Active", "Deprecated", "Sunset Notice"):
        lifecycle = "Active"  # catalogue data-quality issue (e.g. shifted columns)
    return BomLine(
        line_id=line_id, sku_id=sku_id, product_name=s["product_name"], product_family=s["product_family"],
        unit_metric=s["unit_metric"], license_model=s["license_model"], quantity=float(quantity),
        list_price=list_price, lep=lep, net_price=round(net_price, 4), discount_pct=round(disc, 2),
        lifecycle_status=lifecycle, successor_sku_id=s.get("successor_sku_id"), is_auto_attached=auto,
        ssp_documented=(s.get("ssp_published_eur") is not None) or s["license_model"] == "Perpetual",  # no SSP = gap
        overage_rate=s.get("overage_rate_eur"), source=source)


def next_line_id(q: QuoteDraft) -> str:
    n = max([int(l.line_id[1:]) for l in q.lines if l.line_id[:1] == "L" and l.line_id[1:].isdigit()] or [0])
    return f"L{n + 1:03d}"


def build_quote_draft(req: DraftRequest, repo: D365Repository, quote_id: str) -> QuoteDraft:
    sources: dict[str, str] = {}
    opp = repo.get_opportunity(req.opp_id) if req.opp_id else None

    def pick(field: str, user_val, opp_key: str | None = None, default=None):
        if user_val not in (None, ""):
            sources[field] = "user"
            return user_val
        if opp and opp_key and opp.get(opp_key) not in (None, ""):
            sources[field] = "d365"
            return opp[opp_key]
        if default is not None:
            sources[field] = "agent_inferred"
        return default

    motion = pick("deal_motion", req.deal_motion, "deal_motion", "Net New")
    term = int(pick("term_years", req.term_years, "contract_years", 1))
    close = pick("close_date", req.close_date, "close_date")
    close = date.fromisoformat(close) if isinstance(close, str) else close
    start = req.contract_start
    if start is None:
        start = (close + timedelta(days=1)) if close else date.today().replace(day=1)
        sources["contract_start"] = "agent_inferred"
    else:
        sources["contract_start"] = "user"

    q = QuoteDraft(
        quote_id=quote_id, opp_id=req.opp_id,
        account_name=pick("account_name", req.account_name, "account_name", ""),
        segment=pick("segment", req.segment, "account_segment", ""),
        geography=pick("geography", req.geography, "geography", ""),
        deal_motion=motion, deal_type=deal_type_for(motion), currency=req.currency,
        contract_start=start, contract_end=add_years(start, term) - timedelta(days=1), close_date=close or start,
        license_model=req.license_model, mcca_status=req.mcca_status, t_and_c_type=req.t_and_c_type,
        ramp_pct=normalise_ramp(req.ramp_pct, term), submission_notes=req.submission_notes,
        customer_contact=req.customer_contact, attestations=req.attestations,
        pipeline_estimated_acv=float(opp["estimated_acv_eur"]) if opp and opp.get("estimated_acv_eur") else None,
    )
    q.renewal_risk_score = repo.renewal_risk_score(opp, q.account_name)
    if q.deal_type == "Renewal":
        q.previous_contract = repo.previous_contract(req.opp_id)
        if q.previous_contract:
            sources["previous_contract"] = "d365"
    for f in ("currency", "license_model", "mcca_status", "t_and_c_type"):
        sources[f] = "user"

    lines: list[BomLine] = []
    # Renewal: preload the existing (last approved) BOM as the starting point.
    if q.deal_type == "Renewal" and req.preload_existing_bom and not req.lines and req.opp_id:
        prev = repo.latest_quote_for_opp(req.opp_id)
        if prev:
            for l in repo.bom_lines(prev):
                if l.is_auto_attached:
                    continue
                nl = make_line(repo, f"L{len(lines) + 1:03d}", l.sku_id, l.quantity, net_price=l.net_price, source="d365")
                lines.append(nl)
            sources["lines"] = "d365"
            sources["preloaded_from_quote"] = prev  # type: ignore[assignment]
    for lr in req.lines:
        lines.append(make_line(repo, f"L{len(lines) + 1:03d}", lr.sku_id, lr.quantity, lr.discount_pct, lr.net_price))
    q.lines = lines
    q = recompute(q)

    if (req.emulate_cpq_auto_attach and q.deal_type == "New" and q.acv >= AUTO_ATTACH_MIN_ACV
            and not any(l.product_family == "AI Add-on" for l in q.lines)):
        q.lines.append(make_line(repo, next_line_id(q), AUTO_ATTACH_SKU, AUTO_ATTACH_QTY, discount_pct=0,
                                 source="d365", auto=True))
        q = recompute(q)
    q.field_sources = sources  # type: ignore[assignment]
    return q
