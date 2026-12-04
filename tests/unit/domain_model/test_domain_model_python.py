"""Unit tests for the ``domain_model`` analyzer on Python sources (Book Step 7)."""

from __future__ import annotations

import dataclasses
import json
import textwrap
from collections.abc import Mapping

import pytest

from pragmatic_arch.analyzers import domain_model
from pragmatic_arch.analyzers.domain_model import ANALYZER
from pragmatic_arch.core.artifacts import render_block
from pragmatic_arch.core.config import Config, parse_config
from pragmatic_arch.core.facts import ModuleMap, StaticFacts
from pragmatic_arch.core.fs import snapshot_from_texts
from pragmatic_arch.core.model import AnalyzerResult, Finding, Severity
from pragmatic_arch.core.registry import Context


def _src(text: str) -> str:
    return textwrap.dedent(text).lstrip("\n")


ENTITY = _src(
    """
    from dataclasses import dataclass


    @dataclass
    class Order:
        id: int
        status: str
        total_cents: int
    """
)

PAYMENT_SERVICE = _src(
    """
    from shop.billing.domain.model import Order


    class PaymentService:
        def pay(self, order: Order) -> None:
            order.status = "paid"
    """
)

SHIPPING_HANDLER = _src(
    """
    class ShippingHandler:
        def ship(self, order_id: int) -> None:
            order = self.repo.get(order_id)
            order.status = "shipped"
    """
)

BASE_FILES = {
    "shop/billing/domain/model.py": ENTITY,
    "shop/billing/services/payment.py": PAYMENT_SERVICE,
    "shop/billing/handlers/shipping.py": SHIPPING_HANDLER,
}


def _config(complexity: str | None = None, thresholds: Mapping[str, float] | None = None) -> Config:
    data: dict[str, object] = {}
    if complexity is not None:
        data["modules"] = [
            {"name": "billing", "paths": ["shop/billing/**"], "complexity": complexity}
        ]
    if thresholds:
        data["thresholds"] = dict(thresholds)
    return parse_config(data)


def _run(files: Mapping[str, str], context: Context, cfg: Config | None = None) -> AnalyzerResult:
    config = cfg or _config()
    ctx = dataclasses.replace(context, facts=StaticFacts(ModuleMap.from_config(config)))
    return ANALYZER(snapshot_from_texts(files), config, ctx)


def _by_rule(result: AnalyzerResult, rule_id: str) -> list[Finding]:
    return [f for f in result.findings if f.rule_id == rule_id]


# --------------------------------------------------------------------------- spec


def test_spec_declares_name_steps_rules_and_threshold() -> None:
    assert ANALYZER.name == "domain_model"
    assert ANALYZER.steps == (7,)
    ids = {rule.id for rule in ANALYZER.rules}
    assert ids == {
        "DOM-ANEMIC",
        "DOM-COMPLEX-METHOD",
        "DOM-MULTI-AGGREGATE-TX",
        "DOM-PRIMITIVE-SENSITIVE",
    }
    assert ANALYZER.thresholds["max_conditionals"] == 8
    rules = {rule.id: rule for rule in ANALYZER.rules}
    assert rules["DOM-ANEMIC"].category == "anemic-domain-model"
    assert rules["DOM-COMPLEX-METHOD"].category == "tech-debt"
    assert rules["DOM-COMPLEX-METHOD"].added is True
    assert rules["DOM-MULTI-AGGREGATE-TX"].category == "anemic-domain-model"
    assert rules["DOM-MULTI-AGGREGATE-TX"].confidence == "medium"
    assert rules["DOM-PRIMITIVE-SENSITIVE"].category == "unencrypted-sensitive-data"
    assert rules["DOM-PRIMITIVE-SENSITIVE"].confidence == "low"


# --------------------------------------------------------------------------- DOM-ANEMIC


def test_anemic_fires_medium_in_complex_module(context: Context) -> None:
    result = _run(BASE_FILES, context, _config("complex"))
    [finding] = _by_rule(result, "DOM-ANEMIC")
    assert finding.severity is Severity.MEDIUM
    assert finding.confidence == "medium"
    assert finding.location is not None
    assert finding.location.path == "shop/billing/domain/model.py"
    assert finding.location.line == 5
    assert finding.evidence == "class Order:"
    assert finding.key == "Order"
    assert "PaymentService" in finding.message
    assert "ShippingHandler" in finding.message


@pytest.mark.parametrize("complexity", ["crud", "complicated"])
def test_anemic_never_fires_outside_complex_modules(context: Context, complexity: str) -> None:
    result = _run(BASE_FILES, context, _config(complexity))
    assert _by_rule(result, "DOM-ANEMIC") == []


def test_anemic_unknown_complexity_is_info_low_confidence(context: Context) -> None:
    [finding] = _by_rule(_run(BASE_FILES, context), "DOM-ANEMIC")
    assert finding.severity is Severity.INFO
    assert finding.confidence == "low"
    assert "complexity" in finding.message


def test_anemic_needs_two_service_mutators(context: Context) -> None:
    files = {k: v for k, v in BASE_FILES.items() if "shipping" not in k}
    assert _by_rule(_run(files, context, _config("complex")), "DOM-ANEMIC") == []


def test_anemic_min_mutators_threshold_is_configurable(context: Context) -> None:
    files = {k: v for k, v in BASE_FILES.items() if "shipping" not in k}
    cfg = _config("complex", {"anemic_min_mutators": 1})
    assert len(_by_rule(_run(files, context, cfg), "DOM-ANEMIC")) == 1


def test_anemic_ignores_entities_with_behaviour(context: Context) -> None:
    rich = ENTITY + _src(
        """

        def unrelated() -> None:
            pass
        """
    )
    rich = rich.replace(
        "    total_cents: int\n",
        "    total_cents: int\n\n    def pay(self) -> None:\n        self.status = 'paid'\n",
    )
    files = {**BASE_FILES, "shop/billing/domain/model.py": rich}
    assert _by_rule(_run(files, context, _config("complex")), "DOM-ANEMIC") == []


def test_anemic_ignores_frozen_value_objects(context: Context) -> None:
    frozen = ENTITY.replace("@dataclass\n", "@dataclass(frozen=True)\n")
    files = {**BASE_FILES, "shop/billing/domain/model.py": frozen}
    result = _run(files, context, _config("complex"))
    assert _by_rule(result, "DOM-ANEMIC") == []
    assert result.metrics["domain_classes"] == 1
    assert result.metrics["anemic_ratio"] == 0.0


def test_anemic_only_considers_classes_in_domain_paths(context: Context) -> None:
    files = {**BASE_FILES}
    files["shop/billing/util/records.py"] = files.pop("shop/billing/domain/model.py")
    result = _run(files, context, _config("complex"))
    assert _by_rule(result, "DOM-ANEMIC") == []
    assert result.metrics["domain_classes"] == 0
    assert result.metrics["anemic_ratio"] is None


def test_orm_base_classes_are_domain_classes_anywhere(context: Context) -> None:
    orm = _src(
        """
        class Order(Base):
            __tablename__ = "orders"
            id = Column(Integer, primary_key=True)
            status = Column(String)
        """
    )
    files = {**BASE_FILES}
    del files["shop/billing/domain/model.py"]
    files["shop/billing/tables.py"] = orm
    [finding] = _by_rule(_run(files, context, _config("complex")), "DOM-ANEMIC")
    assert finding.location is not None
    assert finding.location.path == "shop/billing/tables.py"


def test_sqlmodel_table_keyword_marks_entity(context: Context) -> None:
    table = _src(
        """
        class Order(OrderBase, table=True):
            id: int
            status: str
        """
    )
    files = {**BASE_FILES}
    del files["shop/billing/domain/model.py"]
    files["shop/billing/tables.py"] = table
    assert len(_by_rule(_run(files, context, _config("complex")), "DOM-ANEMIC")) == 1


def test_mutations_in_tests_do_not_count(context: Context) -> None:
    files = {k: v for k, v in BASE_FILES.items() if "shipping" not in k}
    files["tests/test_shipping.py"] = SHIPPING_HANDLER
    files["shop/billing/tests/handler_test.py"] = SHIPPING_HANDLER
    assert _by_rule(_run(files, context, _config("complex")), "DOM-ANEMIC") == []


def test_self_assignments_in_services_are_not_entity_mutations(context: Context) -> None:
    service = _src(
        """
        class AuditService:
            def touch(self) -> None:
                self.status = "x"
                cls = self
        """
    )
    files = {k: v for k, v in BASE_FILES.items() if "shipping" not in k}
    files["shop/billing/services/audit.py"] = service
    assert _by_rule(_run(files, context, _config("complex")), "DOM-ANEMIC") == []


def test_setattr_setter_calls_and_aug_assign_are_mutations(context: Context) -> None:
    entity = _src(
        """
        class Invoice:
            def __init__(self) -> None:
                self.total = 0
                self.status = "new"

            def set_status(self, value: str) -> None:
                self.status = value

            @property
            def label(self) -> str:
                return self.status

            @label.setter
            def label(self, value: str) -> None:
                self.status = value

            def to_dict(self) -> dict:
                return {"status": self.status}
        """
    )
    services = _src(
        """
        class InvoiceService:
            def close(self, invoice) -> None:
                setattr(invoice, "status", "closed")


        class FeeHandler:
            def add(self, invoice) -> None:
                invoice.total += 5


        class ReopenUseCase:
            def run(self, invoice) -> None:
                invoice.set_status("open")
        """
    )
    files = {"shop/billing/domain/invoice.py": entity, "shop/billing/services.py": services}
    [finding] = _by_rule(_run(files, context, _config("complex")), "DOM-ANEMIC")
    assert "3 " in finding.message


def test_route_functions_and_service_module_functions_are_mutators(context: Context) -> None:
    routes = _src(
        """
        @app.post("/orders/<int:order_id>/cancel")
        def cancel(order_id: int):
            order: Order = load(order_id)
            order.status = "cancelled"


        def helper(order: Order) -> None:
            order.status = "ignored: plain helper outside service files"
        """
    )
    services = _src(
        """
        def refund(order: "Order") -> None:
            order.status = "refunded"
        """
    )
    files = {
        "shop/billing/domain/model.py": ENTITY,
        "shop/billing/web.py": routes,
        "shop/billing/services.py": services,
    }
    [finding] = _by_rule(_run(files, context, _config("complex")), "DOM-ANEMIC")
    assert "web.cancel" in finding.message
    assert "services.refund" in finding.message


def test_variable_names_and_annotations_resolve_entity_types(context: Context) -> None:
    services = _src(
        """
        from typing import Optional


        class AService:
            def run(self, current: Optional[Order], line_item: OrderLine | None) -> None:
                current.status = "a"
                self._order_line.qty = 1


        class BHandler:
            async def run(self) -> None:
                thing = Order(1, "x", 2)
                thing.status = "b"
                other: "OrderLine" = make()
                other.qty = 2
        """
    )
    entity = ENTITY + _src(
        """


        @dataclass
        class OrderLine:
            qty: int
        """
    )
    files = {"shop/billing/domain/model.py": entity, "shop/billing/services/x.py": services}
    result = _run(files, context, _config("complex"))
    assert sorted(f.key for f in _by_rule(result, "DOM-ANEMIC")) == ["Order", "OrderLine"]


def test_domain_metrics_count_and_ratio(context: Context) -> None:
    entities = ENTITY + _src(
        """


        class Customer:
            name: str

            def rename(self, name: str) -> None:
                self.name = name


        class OrderStatus(Enum):
            NEW = 1


        class OrderNotFoundError(Exception):
            pass


        class CreateOrderRequest:
            total: int


        class Meta:
            pass
        """
    )
    files = {**BASE_FILES, "shop/billing/domain/model.py": entities}
    result = _run(files, context, _config("complex"))
    assert result.metrics["domain_classes"] == 2
    assert result.metrics["anemic_ratio"] == 0.5
    assert result.metrics["complex_methods"] == 0
    assert "partial" not in result.metrics


def test_complexity_from_domain_block_in_docs(context: Context) -> None:
    domain = {
        "processes": [],
        "subdomains": [],
        "contexts": [
            {"name": "Billing", "subdomain": "billing", "complexity": "crud"},
            {"name": "Shipping Ops", "subdomain": "x", "complexity": "complex"},
            {"name": 3, "complexity": "complex"},
            {"name": "Ghost", "complexity": "weird"},
            "not-a-mapping",
        ],
        "relations": [],
    }
    docs = "# Context map\n\n" + render_block("domain", domain)
    files = {**BASE_FILES, "docs/architecture/domain/context-map.md": docs}
    assert _by_rule(_run(files, context), "DOM-ANEMIC") == []
    moved = {k.replace("billing", "shipping_ops"): v for k, v in BASE_FILES.items()}
    moved["docs/architecture/domain/context-map.md"] = docs
    [finding] = _by_rule(_run(moved, context), "DOM-ANEMIC")
    assert finding.severity is Severity.MEDIUM


def test_complexity_from_context_map_json_and_module_name(context: Context) -> None:
    data = {"contexts": [{"name": "billing", "complexity": "complex"}]}
    cfg = parse_config({"modules": [{"name": "billing", "paths": ["shop/billing/**"]}]})
    files = {**BASE_FILES, "docs/architecture/domain/context-map.json": json.dumps(data)}
    [finding] = _by_rule(_run(files, context, cfg), "DOM-ANEMIC")
    assert finding.severity is Severity.MEDIUM


@pytest.mark.parametrize(
    "payload",
    ["{not json", "[1, 2]", json.dumps({"contexts": "nope"}), json.dumps({"contexts": None})],
)
def test_invalid_context_maps_are_ignored(context: Context, payload: str) -> None:
    files = {**BASE_FILES, "docs/architecture/context-map.json": payload}
    [finding] = _by_rule(_run(files, context), "DOM-ANEMIC")
    assert finding.severity is Severity.INFO


def test_config_complexity_wins_over_docs(context: Context) -> None:
    data = {"contexts": [{"name": "billing", "complexity": "complex"}]}
    files = {**BASE_FILES, "docs/architecture/context-map.json": json.dumps(data)}
    assert _by_rule(_run(files, context, _config("crud")), "DOM-ANEMIC") == []


def test_complexity_from_facts_module_map(context: Context) -> None:
    mm = ModuleMap({"billing": ("shop/billing",)}, complexity={"billing": "complex"})
    ctx = dataclasses.replace(context, facts=StaticFacts(mm))
    result = ANALYZER(snapshot_from_texts(BASE_FILES), parse_config({}), ctx)
    [finding] = _by_rule(result, "DOM-ANEMIC")
    assert finding.severity is Severity.MEDIUM


# --------------------------------------------------------------------------- DOM-COMPLEX-METHOD


def _ifs(count: int) -> str:
    lines = ["def decide(x):"]
    lines += [f"    if x == {i}:\n        return {i}" for i in range(count)]
    lines.append("    return -1")
    return "\n".join(lines) + "\n"


def test_complex_method_over_threshold(context: Context) -> None:
    result = _run({"app/rules.py": _ifs(9)}, context)
    [finding] = _by_rule(result, "DOM-COMPLEX-METHOD")
    assert finding.severity is Severity.LOW
    assert finding.added is True
    assert finding.location is not None
    assert finding.location.line == 1
    assert finding.key == "decide"
    assert "9" in finding.message
    assert result.metrics["complex_methods"] == 1


def test_complex_method_at_threshold_is_fine(context: Context) -> None:
    assert _by_rule(_run({"app/rules.py": _ifs(8)}, context), "DOM-COMPLEX-METHOD") == []


def test_complex_method_threshold_from_config(context: Context) -> None:
    cfg = _config(thresholds={"max_conditionals": 2})
    assert len(_by_rule(_run({"app/rules.py": _ifs(3)}, context, cfg), "DOM-COMPLEX-METHOD")) == 1


def test_conditionals_count_every_decision_kind(context: Context) -> None:
    code = _src(
        """
        class Pricing:
            def price(self, a, b, c, items):
                if a:
                    pass
                elif b:
                    pass
                x = 1 if c else 2
                ok = a and b and c
                either = a or b
                kept = [i for i in items if i if i > 1]
                match a:
                    case 1:
                        pass
                    case _:
                        pass

                def inner(z):
                    if z:
                        if z:
                            if z:
                                return 1
                return x
        """
    )
    # if, elif, ifexp, and(2), or(1), comprehension ifs(2), one non-wildcard case = 9
    result = _run({"app/pricing.py": code}, context)
    [finding] = _by_rule(result, "DOM-COMPLEX-METHOD")
    assert finding.key == "Pricing.price"
    assert "9 conditionals" in finding.message


def test_complex_method_skips_test_files(context: Context) -> None:
    assert _by_rule(_run({"tests/test_rules.py": _ifs(12)}, context), "DOM-COMPLEX-METHOD") == []


# --------------------------------------------------------------------------- DOM-MULTI-AGGREGATE-TX

TWO_REPOS = _src(
    """
    class PlaceOrderHandler:
        def handle(self, cmd):
            order = Order.place(cmd)
            invoice = Invoice.issue(order)
            self._order_repository.save(order)
            self.invoice_repo.add(invoice)
            self.session.commit()
    """
)


def test_multi_aggregate_tx_unknown_complexity_is_low(context: Context) -> None:
    [finding] = _by_rule(
        _run({"shop/billing/app.py": TWO_REPOS}, context), "DOM-MULTI-AGGREGATE-TX"
    )
    assert finding.severity is Severity.LOW
    assert finding.confidence == "medium"
    assert finding.key == "PlaceOrderHandler.handle"
    assert finding.location is not None
    assert finding.location.line == 2
    assert "invoice_repo" in finding.message
    assert "order_repository" in finding.message


def test_multi_aggregate_tx_complex_is_medium(context: Context) -> None:
    result = _run({"shop/billing/app.py": TWO_REPOS}, context, _config("complex"))
    [finding] = _by_rule(result, "DOM-MULTI-AGGREGATE-TX")
    assert finding.severity is Severity.MEDIUM


def test_multi_aggregate_tx_never_in_crud_modules(context: Context) -> None:
    result = _run({"shop/billing/app.py": TWO_REPOS}, context, _config("crud"))
    assert _by_rule(result, "DOM-MULTI-AGGREGATE-TX") == []


def test_unit_of_work_repositories_count(context: Context) -> None:
    code = _src(
        """
        def allocate(uow, line):
            with uow:
                uow.products.add(line)
                uow.batches.update(line)
                uow.commit()
        """
    )
    assert len(_by_rule(_run({"svc/services.py": code}, context), "DOM-MULTI-AGGREGATE-TX")) == 1


@pytest.mark.parametrize(
    "body",
    [
        "self.order_repo.save(a)\n        self.order_repo.save(b)",
        "session.add(a)\n        session.add(b)",
        "self.order_repo.get(a)\n        self.invoice_repo.find(b)",
        "save(a)\n        repo_save(b)",
    ],
)
def test_multi_aggregate_tx_negatives(context: Context, body: str) -> None:
    code = f"class Handler:\n    def handle(self, a, b, session):\n        {body}\n"
    assert _by_rule(_run({"app/h.py": code}, context), "DOM-MULTI-AGGREGATE-TX") == []


# ------------------------------------------------------------------- DOM-PRIMITIVE-SENSITIVE

SENSITIVE = _src(
    """
    @dataclass
    class Customer:
        id: int
        ssn: str
        email: str
        contact_phone: Optional[str]
        card_number_last4: str
        email_hash: str
        iban: EncryptedStr
        nickname: str
        ClassVarThing: ClassVar[str] = "x"
        card_number = Column(String(19))
        bank_account = models.CharField(max_length=34)
        tax_id = mapped_column(Integer)
        passport = Column(Text())

        def rename(self, name: str) -> None:
            self.nickname = name
    """
)


def test_primitive_sensitive_flags_plain_string_fields(context: Context) -> None:
    result = _run({"crm/domain/customer.py": SENSITIVE}, context)
    found = {f.key: f for f in _by_rule(result, "DOM-PRIMITIVE-SENSITIVE")}
    assert set(found) == {
        "Customer.ssn",
        "Customer.email",
        "Customer.contact_phone",
        "Customer.card_number",
        "Customer.bank_account",
        "Customer.passport",
    }
    assert found["Customer.ssn"].severity is Severity.LOW
    assert found["Customer.ssn"].confidence == "low"
    assert found["Customer.email"].severity is Severity.INFO
    assert found["Customer.contact_phone"].severity is Severity.INFO
    assert found["Customer.ssn"].location is not None
    assert found["Customer.ssn"].location.line == 4
    assert found["Customer.ssn"].evidence == "ssn: str"


def test_primitive_sensitive_skips_dtos_and_non_domain_classes(context: Context) -> None:
    dto = SENSITIVE.replace("class Customer:", "class CustomerRequest:")
    assert _by_rule(_run({"crm/domain/customer.py": dto}, context), "DOM-PRIMITIVE-SENSITIVE") == []
    plain = {"crm/util/customer.py": SENSITIVE}
    assert _by_rule(_run(plain, context), "DOM-PRIMITIVE-SENSITIVE") == []


# --------------------------------------------------------------------------- robustness


def test_syntax_errors_are_reported_not_raised(context: Context) -> None:
    result = _run({"app/broken.py": "def (:\n", "app/ok.py": "x = 1\n"}, context)
    assert result.findings == ()
    assert len(result.errors) == 1
    assert "app/broken.py" in result.errors[0]


def test_many_errors_are_capped(context: Context) -> None:
    files = {f"app/broken_{i:02d}.py": "def (:\n" for i in range(30)}
    result = _run(files, context)
    assert len(result.errors) == domain_model.MAX_ERRORS + 1
    assert result.errors[-1].startswith("10 more")


def test_deadline_returns_partial_result(context: Context) -> None:
    expired = dataclasses.replace(context, deadline=0.0, clock=lambda: 1.0)
    result = ANALYZER(snapshot_from_texts(BASE_FILES), parse_config({}), expired)
    assert result.metrics["partial"] is True
    assert any("deadline" in e for e in result.errors)


def test_findings_are_sorted_deterministically(context: Context) -> None:
    files = {"b/rules.py": _ifs(9), "a/rules.py": _ifs(10), **BASE_FILES}
    result = _run(files, context)
    keys = [
        (f.location.path if f.location else "", f.location.line if f.location else 0)
        for f in result.findings
    ]
    assert keys == sorted(keys)
