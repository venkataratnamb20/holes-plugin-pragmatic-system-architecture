"""Unit tests for the regex-lite (Java, C#, TypeScript) half of ``domain_model``."""

from __future__ import annotations

import dataclasses
import textwrap
from collections.abc import Mapping

import pytest

from pragmatic_arch.analyzers.domain_model import ANALYZER, mask_code
from pragmatic_arch.core.config import Config, parse_config
from pragmatic_arch.core.facts import ModuleMap, StaticFacts
from pragmatic_arch.core.fs import snapshot_from_texts
from pragmatic_arch.core.model import AnalyzerResult, Finding, Severity
from pragmatic_arch.core.registry import Context


def _src(text: str) -> str:
    return textwrap.dedent(text).lstrip("\n")


def _run(
    files: Mapping[str, str], context: Context, complexity: str | None = None
) -> AnalyzerResult:
    data: dict[str, object] = {}
    if complexity:
        data["modules"] = [
            {"name": "ordering", "paths": ["src/Ordering/**"], "complexity": complexity}
        ]
    cfg: Config = parse_config(data)
    ctx = dataclasses.replace(context, facts=StaticFacts(ModuleMap.from_config(cfg)))
    return ANALYZER(snapshot_from_texts(files), cfg, ctx)


def _by_rule(result: AnalyzerResult, rule_id: str) -> list[Finding]:
    return [f for f in result.findings if f.rule_id == rule_id]


# --------------------------------------------------------------------------- masking


def test_mask_code_blanks_comments_and_strings_preserving_layout() -> None:
    code = (
        'var s = "if (x) { }"; // if (y) {\n'
        "/* if (z) {\n } */ char c = '{';\n"
        'var v = @"a ""{"" b"; var t = `x ${ "{" } y`;\n'
        'var r = """\n{ if\n""";\n'
    )
    masked = mask_code(code)
    assert len(masked) == len(code)
    assert [i for i, ch in enumerate(masked) if ch == "\n"] == [
        i for i, ch in enumerate(code) if ch == "\n"
    ]
    assert "{" not in masked
    assert "if (" not in masked
    assert masked.startswith("var s = ")


def test_mask_code_handles_unterminated_literals() -> None:
    for code in ('x = "abc\ny = 1;', "/* never closed { if (a)", "s = `open {"):
        masked = mask_code(code)
        assert len(masked) == len(code)
        assert "{" not in masked


# --------------------------------------------------------------------------- C#

CS_ENTITY = _src(
    """
    namespace Shop.Ordering.Domain;

    [Table("orders")]
    public class Order
    {
        public Guid Id { get; set; }
        public string Status { get; set; } = "new";
        public List<OrderLine> Lines { get; set; } = new();
        public decimal Total => Lines.Sum(l => l.Price);
        private readonly int _version;

        public Order() { }
    }
    """
)

CS_SERVICE = _src(
    """
    public class OrderService
    {
        private readonly IOrderRepository _orders;

        public async Task Pay(Guid id)
        {
            var order = await _orders.GetAsync(id);
            order.Status = "paid"; // was == "new"
        }
    }
    """
)

CS_HANDLER = _src(
    """
    public sealed class ShipOrderHandler : IRequestHandler<ShipOrder>
    {
        public Task Handle(ShipOrder cmd, Order current)
        {
            current.Status = "shipped";
            if (current.Status == "x") { return Task.CompletedTask; }
            return Task.CompletedTask;
        }
    }
    """
)


def _cs_files() -> dict[str, str]:
    return {
        "src/Ordering/Ordering.Domain/Order.cs": CS_ENTITY,
        "src/Ordering/Ordering.Application/OrderService.cs": CS_SERVICE,
        "src/Ordering/Ordering.Application/ShipOrderHandler.cs": CS_HANDLER,
    }


def test_csharp_anemic_entity_mutated_by_two_services(context: Context) -> None:
    result = _run(_cs_files(), context, "complex")
    [finding] = _by_rule(result, "DOM-ANEMIC")
    assert finding.severity is Severity.MEDIUM
    assert finding.key == "Order"
    assert finding.location is not None
    assert finding.location.path == "src/Ordering/Ordering.Domain/Order.cs"
    assert finding.location.line == 4
    assert result.metrics["domain_classes"] == 1
    assert result.metrics["anemic_ratio"] == 1.0


def test_csharp_crud_module_never_anemic(context: Context) -> None:
    assert _by_rule(_run(_cs_files(), context, "crud"), "DOM-ANEMIC") == []


def test_csharp_rich_entity_with_private_setters_is_not_anemic(context: Context) -> None:
    rich = _src(
        """
        public class Order : Entity, IAggregateRoot
        {
            public string Status { get; private set; }
            private string _note;

            private Order() { }

            public void Pay()
            {
                if (Status == "paid") throw new InvalidOperationException();
                Status = "paid";
            }
        }
        """
    )
    files = {**_cs_files(), "src/Ordering/Ordering.Domain/Order.cs": rich}
    result = _run(files, context, "complex")
    assert _by_rule(result, "DOM-ANEMIC") == []
    assert result.metrics["anemic_ratio"] == 0.0


def test_csharp_records_interfaces_and_dtos_are_not_entities(context: Context) -> None:
    code = _src(
        """
        public record OrderPlaced(Guid Id);
        public record class OrderSnapshot { public string Status { get; set; } }
        public interface IOrder { string Status { get; set; } }
        public class OrderDto { public string Status { get; set; } }
        public enum OrderState { New, Paid }
        public class Money { public decimal Amount { get; init; } }
        """
    )
    result = _run({"src/Ordering/Domain/Types.cs": code}, context, "complex")
    assert result.metrics["domain_classes"] == 2
    assert result.metrics["anemic_ratio"] == 0.0


def test_csharp_complex_method(context: Context) -> None:
    branches = "\n".join(f"        if (x == {i}) return {i};" for i in range(9))
    code = (
        "public class Rules\n{\n    public int Decide(int x)\n    {\n"
        + branches
        + "\n        return x > 1 ? 1 : 0;\n    }\n}\n"
    )
    result = _run({"src/Rules.cs": code}, context)
    [finding] = _by_rule(result, "DOM-COMPLEX-METHOD")
    assert finding.key == "Rules.Decide"
    assert finding.location is not None
    assert finding.location.line == 3
    assert "10 conditionals" in finding.message


def test_csharp_logical_operators_and_switch_cases_count(context: Context) -> None:
    code = _src(
        """
        public class Rules
        {
            public int Decide(int x, bool a, bool b)
            {
                switch (x)
                {
                    case 1: return 1;
                    case 2: return 2;
                    default: return a && b || a ? 3 : 4;
                }
                var y = x?.ToString() ?? "";
                int? z = null;
            }
        }
        """
    )
    # case(2) + && + || + ternary = 5 -> below 8: no finding, but counted via threshold 4
    cfg = parse_config({"thresholds": {"max_conditionals": 4}})
    result = ANALYZER(snapshot_from_texts({"src/Rules.cs": code}), cfg, context)
    [finding] = _by_rule(result, "DOM-COMPLEX-METHOD")
    assert "5 conditionals" in finding.message


def test_csharp_multi_aggregate_transaction(context: Context) -> None:
    code = _src(
        """
        public class PlaceOrderCommandHandler
        {
            public async Task Handle(PlaceOrder cmd)
            {
                await _orderRepository.AddAsync(order);
                _invoiceRepository.Save(invoice);
                _orderRepository.Update(order);
            }

            public void Single() { _orderRepository.Add(order); _logger.Add(x); }
        }
        """
    )
    result = _run({"src/Ordering/Application/Handler.cs": code}, context, "complex")
    [finding] = _by_rule(result, "DOM-MULTI-AGGREGATE-TX")
    assert finding.severity is Severity.MEDIUM
    assert finding.key == "PlaceOrderCommandHandler.Handle"
    assert finding.location is not None
    assert finding.location.line == 3
    crud = _run({"src/Ordering/Application/Handler.cs": code}, context, "crud")
    assert _by_rule(crud, "DOM-MULTI-AGGREGATE-TX") == []


def test_csharp_sensitive_properties(context: Context) -> None:
    code = _src(
        """
        public class Customer
        {
            public string Email { get; set; }
            public string Iban { get; private set; }
            public EncryptedString Ssn { get; set; }
            public string CardLast4 { get; set; }
            public void Rename() { }
        }
        """
    )
    result = _run({"src/Crm/Domain/Customer.cs": code}, context)
    found = {f.key: f.severity for f in _by_rule(result, "DOM-PRIMITIVE-SENSITIVE")}
    assert found == {"Customer.Email": Severity.INFO, "Customer.Iban": Severity.LOW}


# --------------------------------------------------------------------------- Java

JAVA_ENTITY = _src(
    """
    package shop.ordering.domain;

    @Entity
    @Table(name = "orders", indexes = {@Index(columnList = "status")})
    public class Order {
        @Id
        private Long id;
        private String status;
        private String ssn;
        private final String createdBy = "x";
        public static final int MAX = 3;

        public Order() {}

        public Long getId() { return id; }
        public String getStatus() { return status; }
        public void setStatus(String status) { this.status = status; }
        public boolean isNew() { return status == null; }
    }
    """
)

JAVA_SERVICES = _src(
    """
    @Service
    public class OrderService {
        public void pay(Order order) {
            order.setStatus("paid");
        }
    }

    class RefundController {
        void refund(long id) {
            Order o = repo.findById(id);
            o.setStatus("refunded");
        }
    }
    """
)


def test_java_pojo_entity_mutated_via_setters(context: Context) -> None:
    files = {
        "src/Ordering/domain/Order.java": JAVA_ENTITY,
        "src/Ordering/app/Services.java": JAVA_SERVICES,
    }
    result = _run(files, context, "complex")
    [finding] = _by_rule(result, "DOM-ANEMIC")
    assert finding.key == "Order"
    assert finding.location is not None
    assert finding.location.line == 5
    sensitive = _by_rule(result, "DOM-PRIMITIVE-SENSITIVE")
    assert [f.key for f in sensitive] == ["Order.ssn"]


def test_java_entity_with_logic_in_setter_is_rich(context: Context) -> None:
    rich = JAVA_ENTITY.replace(
        "public void setStatus(String status) { this.status = status; }",
        "public void setStatus(String status) {\n"
        "        if (status == null) { throw new IllegalArgumentException(); }\n"
        "        this.status = status;\n    }",
    )
    files = {
        "src/Ordering/domain/Order.java": rich,
        "src/Ordering/app/Services.java": JAVA_SERVICES,
    }
    assert _by_rule(_run(files, context, "complex"), "DOM-ANEMIC") == []


# --------------------------------------------------------------------------- TypeScript

TS_ENTITY = _src(
    """
    export class Order {
      id: string;
      status?: string = "new";
      readonly createdAt: Date;
      private secret: string;
      constructor(id: string) {
        this.id = id;
      }
      get label(): string { return this.status ?? ""; }
    }

    export interface OrderView { status: string }
    """
)

TS_SERVICES = _src(
    """
    export class OrderService {
      pay(order: Order): void {
        order.status = "paid";
      }
    }

    export class CancelHandler {
      handle = async (id: string) => {
        const order = new Order(id);
        order.status = "cancelled";
      };
    }

    export function helper(order: Order) {
      order.status = "x";
    }
    """
)


def test_typescript_public_fields_mutated_by_services(context: Context) -> None:
    files = {"src/Ordering/models/order.ts": TS_ENTITY, "src/Ordering/services.ts": TS_SERVICES}
    result = _run(files, context)
    [finding] = _by_rule(result, "DOM-ANEMIC")
    assert finding.severity is Severity.INFO
    assert finding.confidence == "low"
    assert result.metrics["domain_classes"] == 1


def test_typescript_arrow_property_is_behaviour(context: Context) -> None:
    rich = TS_ENTITY.replace(
        "  get label()", "  pay = () => {\n    this.status = 'paid';\n  };\n  get label()"
    )
    files = {"src/Ordering/models/order.ts": rich, "src/Ordering/services.ts": TS_SERVICES}
    assert _by_rule(_run(files, context), "DOM-ANEMIC") == []


def test_typescript_function_declarations_are_measured(context: Context) -> None:
    body = "\n".join(f"  if (x === {i}) {{ return {i}; }}" for i in range(9))
    code = f"export function decide(x: number): number {{\n{body}\n  return 0;\n}}\n"
    result = _run({"src/rules.ts": code, "src/rules.js": code}, context)
    findings = _by_rule(result, "DOM-COMPLEX-METHOD")
    assert sorted(f.location.path for f in findings if f.location) == [
        "src/rules.js",
        "src/rules.ts",
    ]
    assert {f.key for f in findings} == {"decide"}


@pytest.mark.parametrize(
    "path",
    [
        "src/Ordering/Domain.Tests/OrderTests.cs",
        "src/__tests__/order.test.ts",
        "src/order.spec.ts",
        "src/test/java/OrderTest.java",
        "src/Migrations/20240101_Init.cs",
        "src/Order.Designer.cs",
        "types/index.d.ts",
        "static/app.min.js",
    ],
)
def test_tests_generated_and_vendored_files_are_skipped(context: Context, path: str) -> None:
    branches = "\n".join(f"        if (x == {i}) return {i};" for i in range(12))
    code = (
        "public class Rules\n{\n    public int Decide(int x)\n    {\n" + branches + "\n    }\n}\n"
    )
    assert _by_rule(_run({path: code}, context), "DOM-COMPLEX-METHOD") == []


def test_unbalanced_braces_do_not_crash(context: Context) -> None:
    code = "public class Broken {\n  public void Run() {\n    if (x) {\n"
    result = _run({"src/Broken.cs": code, "src/Other.ts": "class A { m( { "}, context)
    assert result.errors == ()
