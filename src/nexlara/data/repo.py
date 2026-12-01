"""Mock D365 repository backed by the Appendix-A CSVs.

In production this interface would be implemented against Dataverse (D365 Sales / CPQ) and ONE360;
for the POC it reads the synthetic CSVs into pandas once and serves read-only lookups.
"""
from __future__ import annotations

from datetime import date
from functools import lru_cache
from pathlib import Path

import pandas as pd

from nexlara.config import get_settings
from nexlara.models import Attestations, BomLine, PreviousContract, QuoteDraft, deal_type_for

FILES = {
    "opps": "opportunity_pipeline.csv",
    "quotes": "quote_header.csv",
    "bom": "bom_line_items.csv",
    "flags": "dhi_flags.csv",
    "events": "approval_events.csv",
    "skus": "sku_catalogue.csv",
    "renewals": "renewal_risk_signals.csv",
    "kpis": "kpi_benchmarks.csv",
}

RESOLVED_FLAG_STATUSES = {"Mitigated", "Accepted", "Waived"}


def _none(v):
    if v is None:
        return None
    try:
        if pd.isna(v):
            return None
    except (TypeError, ValueError):
        pass
    return v


def _date(v) -> date | None:
    v = _none(v)
    if v is None:
        return None
    return pd.to_datetime(v).date()


def _bool(v) -> bool:
    v = _none(v)
    if v is None:
        return False
    if isinstance(v, str):
        return v.strip().lower() == "true"
    return bool(v)


class D365Repository:
    def __init__(self, data_dir: Path):
        self.data_dir = data_dir
        self.t: dict[str, pd.DataFrame] = {k: pd.read_csv(data_dir / f) for k, f in FILES.items()}
        self.t["skus"] = self.t["skus"].set_index("sku_id", drop=False)

    # ---------------- lookups ----------------
    @property
    def opportunities(self) -> pd.DataFrame:
        return self.t["opps"]

    @property
    def quotes(self) -> pd.DataFrame:
        return self.t["quotes"]

    @property
    def catalogue(self) -> pd.DataFrame:
        return self.t["skus"]

    def get_opportunity(self, opp_id: str) -> dict | None:
        df = self.t["opps"]
        row = df[df.opp_id == opp_id]
        return {k: _none(v) for k, v in row.iloc[0].to_dict().items()} if len(row) else None

    def find_opportunities(self, account_query: str) -> list[dict]:
        df = self.t["opps"]
        hit = df[df.account_name.str.contains(account_query, case=False, na=False)]
        return [{k: _none(v) for k, v in r.items()} for r in hit.to_dict("records")]

    def catalogue_dict(self) -> dict[str, dict]:
        """Reference data for the Rules Service (cleaned, JSON-safe)."""
        if not hasattr(self, "_cat_dict"):
            out = {}
            for r in self.catalogue.to_dict("records"):
                d = {k: _none(v) for k, v in r.items()}
                for b in ("pre_approved_config_eligible", "is_auto_attach_eligible"):
                    d[b] = _bool(d.get(b))
                out[d["sku_id"]] = d
            self._cat_dict = out
        return self._cat_dict

    def get_sku(self, sku_id: str) -> dict | None:
        if sku_id not in self.catalogue.index:
            return None
        return {k: _none(v) for k, v in self.catalogue.loc[sku_id].to_dict().items()}

    def search_skus(self, query: str = "", family: str | None = None, license_model: str | None = None,
                    active_only: bool = True) -> list[dict]:
        df = self.catalogue
        if query:
            q = query.lower()
            df = df[df.product_name.str.lower().str.contains(q) | df.sku_id.str.lower().str.contains(q)
                    | df.product_family.str.lower().str.contains(q)]
        if family:
            df = df[df.product_family.str.lower() == family.lower()]
        if license_model:
            df = df[df.license_model.str.lower() == license_model.lower()]
        if active_only:
            df = df[~df.product_lifecycle_status.isin(["Deprecated", "Sunset Notice"])]
        cols = ["sku_id", "product_name", "product_family", "unit_metric", "license_model", "list_price_eur",
                "lep_eur", "standard_discount_ceiling_pct", "pre_approved_config_eligible",
                "pre_approved_discount_band_pct", "ssp_published_eur", "product_lifecycle_status"]
        return [{k: _none(v) for k, v in r.items()} for r in df[cols].to_dict("records")]

    def get_renewal_risk(self, account_name: str) -> dict | None:
        df = self.t["renewals"]
        row = df[df.account_name.str.lower() == (account_name or "").lower()]
        return {k: _none(v) for k, v in row.iloc[0].to_dict().items()} if len(row) else None

    def quotes_for_opp(self, opp_id: str) -> pd.DataFrame:
        return self.t["quotes"][self.t["quotes"].opp_id == opp_id].sort_values("quote_version")

    def flags_for_quote(self, quote_id: str) -> pd.DataFrame:
        return self.t["flags"][self.t["flags"].quote_id == quote_id]

    def events_for_quote(self, quote_id: str) -> pd.DataFrame:
        return self.t["events"][self.t["events"].quote_id == quote_id].sort_values("timestamp")

    def quote_row(self, quote_id: str) -> dict:
        df = self.t["quotes"]
        return {k: _none(v) for k, v in df[df.quote_id == quote_id].iloc[0].to_dict().items()}

    # ---------------- historical quote -> QuoteDraft ----------------
    def bom_lines(self, quote_id: str, quote_flags: pd.DataFrame | None = None) -> list[BomLine]:
        bom = self.t["bom"][self.t["bom"].quote_id == quote_id]
        flags = quote_flags if quote_flags is not None else self.flags_for_quote(quote_id)
        aai_open = ((flags.flag_code == "DHI-C-003") & (~flags.status.isin(RESOLVED_FLAG_STATUSES))).any()
        lines: list[BomLine] = []
        for r in bom.to_dict("records"):
            sku = self.get_sku(r["sku_id"]) or {}
            auto = _bool(r["is_auto_attached"])
            rationale = None
            if auto and not aai_open:
                rationale = "Historical: inclusion accepted in CPQ (no open DHI-C-003)."
            lines.append(BomLine(
                line_id=r["bom_id"], sku_id=r["sku_id"], product_name=r["product_name"],
                product_family=r["product_family"], unit_metric=r["unit_metric"],
                license_model=r["license_model"], quantity=float(r["quantity"]),
                list_price=float(r["list_price_per_unit_eur"]), lep=float(r["lep_per_unit_eur"]),
                net_price=float(r["net_price_per_unit_eur"]), discount_pct=float(r["discount_pct"]),
                lifecycle_status=r["product_lifecycle_status"],
                successor_sku_id=_none(sku.get("successor_sku_id")),
                is_auto_attached=auto, auto_attach_rationale=rationale,
                ssp_documented=_bool(r["ssp_documented"]),
                overage_rate=_none(r["overage_rate_per_unit_eur"]) or _none(sku.get("overage_rate_eur")),
                year1_acv=float(r["year1_acv_eur"]), total_acv=float(r["total_acv_eur"]),
                source="historical",
            ))
        return lines

    def historical_quote(self, quote_id: str) -> QuoteDraft:
        """Rebuild a historical CPQ quote as a QuoteDraft so it can be replayed through the Rules Service.

        Policy evidence that has no column in the CSVs (SoW, bypass documentation, maintenance rate, ...)
        is derived from the historical DHI flags: an unresolved flag means the evidence was missing.
        """
        q = self.quote_row(quote_id)
        opp = self.get_opportunity(q["opp_id"]) or {}
        flags = self.flags_for_quote(quote_id)

        def flag_state(code: str) -> bool | None:
            f = flags[flags.flag_code == code]
            if not len(f):
                return None
            return bool(f.status.isin(RESOLVED_FLAG_STATUSES).all())

        att = Attestations()
        notes = ""
        if (s := flag_state("DHI-SV-001")) is not None:
            att.has_fixed_fee_services, att.sow_signed = True, s
        if (s := flag_state("DHI-SV-002")) is not None:
            att.subcontractor_rate_within_ceiling = s
        if (s := flag_state("DHI-AB-001")) is not None:
            notes = "Approval bypass referenced: offline CFO pre-approval."
            att.bypass_documentation_attached = s
        if (s := flag_state("DHI-OP-001")) is not None:
            att.maintenance_rate_pct = 18.0 if s else 15.0
        if (s := flag_state("DHI-OP-002")) is not None:
            att.commercialisation_path_approved = s
        if (s := flag_state("DHI-C-008")) is not None:
            att.revenue_allocation_schedule = s

        motion = q["deal_motion"]
        return QuoteDraft(
            quote_id=quote_id, opp_id=q["opp_id"], account_name=opp.get("account_name") or "",
            segment=opp.get("account_segment") or "", geography=opp.get("geography") or "",
            deal_motion=motion, deal_type=deal_type_for(motion), currency=q["currency"],
            contract_start=_date(q["contract_start_date"]), contract_end=_date(q["contract_end_date"]),
            close_date=_date(q["close_date"]), license_model=q["license_model"],
            mcca_status=q["mcca_status"], t_and_c_type=q["t_and_c_type"],
            declared_total_acv=float(q["total_acv_eur"]) if q.get("total_acv_eur") is not None else None,
            pipeline_estimated_acv=float(opp["estimated_acv_eur"]) if opp.get("estimated_acv_eur") is not None else None,
            renewal_risk_score=self.renewal_risk_score(opp, opp.get("account_name")),
            previous_contract=self.previous_contract(q["opp_id"], int(q["quote_version"])),
            submission_notes=notes, lines=self.bom_lines(quote_id, flags), attestations=att,
            version=int(q["quote_version"]),
        )

    def renewal_risk_score(self, opp: dict | None, account_name: str | None) -> float | None:
        """Opportunity risk score, else the account's renewal risk signal."""
        if opp and opp.get("renewal_risk_score") is not None:
            return float(opp["renewal_risk_score"])
        risk = self.get_renewal_risk(account_name or "")
        return float(risk["renewal_risk_score"]) if risk and risk.get("renewal_risk_score") is not None else None

    def previous_contract(self, opp_id: str | None, before_version: int | None = None) -> PreviousContract | None:
        """Terms of the last APPROVED quote on the opportunity (the contract being renewed / amended)."""
        if not opp_id:
            return None
        qs = self.quotes_for_opp(opp_id)
        qs = qs[qs.quote_status == "Approved"]
        if before_version is not None:
            qs = qs[qs.quote_version < before_version]
        if not len(qs):
            return None
        row = {k: _none(v) for k, v in qs.iloc[-1].to_dict().items()}
        start, end = _date(row["contract_start_date"]), _date(row["contract_end_date"])
        years = round(((end - start).days + 1) / 365.25, 2) if start and end else None
        models = sorted({l.license_model for l in self.bom_lines(row["quote_id"])})
        return PreviousContract(quote_id=row["quote_id"], term_years=years, license_models=models)

    def flag_outcomes(self) -> dict[str, dict]:
        """How often quotes carrying each DHI flag were approved anyway (decided quotes only)."""
        if not hasattr(self, "_flag_outcomes"):
            q = self.t["quotes"][["quote_id", "quote_status"]]
            f = self.t["flags"][["quote_id", "flag_code"]].drop_duplicates().merge(q, on="quote_id")
            f = f[f.quote_status.isin(["Approved", "Rejected"])]
            out = {}
            for code, g in f.groupby("flag_code"):
                approved = int((g.quote_status == "Approved").sum())
                out[code] = {"decided": int(len(g)), "approved": approved, "approval_rate": round(approved / len(g), 2)}
            self._flag_outcomes = out
        return self._flag_outcomes

    def latest_quote_for_opp(self, opp_id: str) -> str | None:
        qs = self.quotes_for_opp(opp_id)
        if not len(qs):
            return None
        approved = qs[qs.quote_status == "Approved"]
        pick = approved if len(approved) else qs
        return pick.sort_values("quote_version").iloc[-1]["quote_id"]


@lru_cache
def get_repo() -> D365Repository:
    s = get_settings()
    return D365Repository(s.path(s.data_dir))
