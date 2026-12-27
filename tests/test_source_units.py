"""Unit tests for declaration slicing on top of the lexer. Every source here is synthetic."""

import unittest

from contract_reference_detection.source_units import (
    contract_ranges,
    declaration_units,
    direct_dependencies,
    enclosing,
    functions,
    representations,
    signature,
    top_members,
)

SOURCE = """// SPDX-License-Identifier: MIT
pragma solidity ^0.8.20;

contract Vault {
    uint256 public total; // state with a comment
    event Deposited(address who, uint256 amount);

    struct Entry { uint256 amount; }

    modifier onlyOwner() { require(msg.sender == owner); _; }

    constructor() { owner = msg.sender; }

    function deposit(uint amount) public payable {
        total += amount;
        Entry memory e = Entry({amount: amount});
        _record(e);
    }

    function _record(Entry memory e) internal { entries.push(e); }

    function withdraw() public onlyOwner returns (bool ok) {
        string memory label = "function fake() {";
        return true;
    }

    receive() external payable { deposit(0); }

    fallback() external payable {}

    function abstract1(uint x) public;
}

library Math {
    function add(uint a, uint b) internal pure returns (uint256) { return a + b; }
}
"""


class DeclarationTests(unittest.TestCase):
    """Callable units and their exact source spans."""

    def test_units_in_source_order_with_names(self):
        self.assertEqual(
            [u.symbol for u in declaration_units(SOURCE)],
            [
                "onlyOwner",
                "constructor",
                "deposit",
                "_record",
                "withdraw",
                "receive",
                "fallback",
                "add",
            ],
        )

    def test_unit_span_is_the_exact_declaration_text(self):
        deposit = declaration_units(SOURCE)[2]
        text = SOURCE[deposit.start : deposit.end]
        self.assertTrue(text.startswith("function deposit("))
        self.assertTrue(text.endswith("}"))
        self.assertIn("_record(e);", text)

    def test_unbalanced_body_raises(self):
        with self.assertRaises(ValueError):
            declaration_units("contract A { function f() {")


class ContractAndSignatureTests(unittest.TestCase):
    """Contracts, parameter normalisation and signatures."""

    def test_contract_ranges_name_the_body(self):
        ranges = contract_ranges(SOURCE)
        self.assertEqual([name for name, _, _ in ranges], ["Vault", "Math"])
        body = SOURCE[ranges[0][1] : ranges[0][2]]
        self.assertTrue(body.strip().startswith("uint256 public total"))
        self.assertTrue(body.rstrip().endswith("public;"))

    def test_signature_normalizes_types_and_drops_names(self):
        self.assertEqual(
            signature("function f(address to, uint amount, bytes memory data) returns (bool) {}"),
            ("f", ["address", "uint256", "bytes"]),
        )
        self.assertEqual(signature("constructor() {}"), ("constructor", []))
        self.assertEqual(signature("function() external payable {}"), ("fallback", []))
        self.assertEqual(signature("modifier onlyOwner() { _; }"), ("onlyOwner", []))

    def test_signature_without_parameter_list_raises(self):
        with self.assertRaises(ValueError):
            signature("uint256 x;")


class MappingTests(unittest.TestCase):
    """Line spans, identities and enclosing functions."""

    def setUp(self):
        self.rows = functions(SOURCE, "abc")

    def test_identity_and_line_span(self):
        deposit = self.rows[2]
        self.assertEqual(deposit["identity"], ["abc", "Vault", "deposit", ["uint256"]])
        self.assertEqual((deposit["start"], deposit["end"]), (14, 18))
        add = self.rows[7]
        self.assertEqual(add["identity"][1], "Math")
        self.assertEqual((add["start"], add["end"]), (35, 35))

    def test_receive_and_fallback_keep_their_keyword(self):
        self.assertEqual([r["identity"][2] for r in self.rows[5:7]], ["receive", "fallback"])

    def test_enclosing_resolves_unique_and_rejects_gaps_or_ambiguity(self):
        self.assertEqual(enclosing(self.rows, 16)["identity"][2], "deposit")
        self.assertIsNone(enclosing(self.rows, 19))
        overlapping = [{"start": 1, "end": 3}, {"start": 2, "end": 4}]
        self.assertIsNone(enclosing(overlapping, 3))


class MemberTests(unittest.TestCase):
    """Contract members and same-contract dependencies."""

    def test_top_members_lists_direct_members_only(self):
        members = top_members(SOURCE, contract_ranges(SOURCE)[0])
        self.assertEqual(
            [m["name"] for m in members],
            [
                "total",
                "Deposited",
                "Entry",
                "onlyOwner",
                "constructor",
                "deposit",
                "_record",
                "withdraw",
                "receive",
                "fallback",
                "abstract1",
            ],
        )
        self.assertEqual(
            (members[0]["start"], members[0]["end"], members[0]["contract"]), (5, 5, "Vault")
        )

    def test_direct_dependencies_are_unique_outside_members_named_in_the_body(self):
        deps = direct_dependencies(SOURCE, 14, 18, "abc")
        self.assertEqual([d["name"] for d in deps], ["total", "Entry", "_record"])

    def test_direct_dependencies_empty_when_line_matches_no_function(self):
        self.assertEqual(direct_dependencies(SOURCE, 19, 19, "abc"), [])


class RepresentationTests(unittest.TestCase):
    """Function-only text and text with same-file context."""

    def test_function_only_is_the_exact_body(self):
        units = declaration_units(SOURCE)
        result = representations(SOURCE)
        self.assertEqual(len(result["function"]), 8)
        self.assertEqual(result["function"][2], SOURCE[units[2].start : units[2].end])

    def test_with_context_adds_declarations_and_called_helpers(self):
        result = representations(SOURCE)
        context = result["with_context"][2]
        self.assertIn("event Deposited", context)
        self.assertIn("function _record(", context)
        self.assertLess(context.index("event Deposited"), context.index("function deposit("))

    def test_share_declarations_puts_them_only_before_the_first(self):
        result = representations(SOURCE, share_declarations=True)
        self.assertIn("event Deposited", result["with_context"][0])
        self.assertNotIn("event Deposited", result["with_context"][2])

    def test_selected_limits_output(self):
        units = declaration_units(SOURCE)
        result = representations(SOURCE, selected={units[2]})
        self.assertEqual(len(result["function"]), 1)
        self.assertTrue(result["function"][0].startswith("function deposit("))


class EdgeCaseTests(unittest.TestCase):
    """Constructs that a naive brace counter gets wrong; the lexer must not."""

    def test_assembly_block_and_odd_literals_stay_inside_one_unit(self):
        source = (
            "contract A { function f(uint x) public { assembly { let y := 1 } "
            "uint z = 1_000_0; } function g() external {} }"
        )
        units = declaration_units(source)
        self.assertEqual([u.symbol for u in units], ["f", "g"])
        self.assertIn("assembly { let y := 1 }", source[units[0].start : units[0].end])

    def test_interface_stub_is_skipped_and_old_style_constructor_is_a_function(self):
        source = (
            "interface I { function f() external; } contract B { "
            "function B() public { } function f() public {} }"
        )
        self.assertEqual([u.symbol for u in declaration_units(source)], ["B", "f"])

    def test_braces_inside_comments_and_strings_are_not_braces(self):
        source = 'contract C { // }\nfunction f() public { string memory s = "}{"; /* { */ } }'
        units = declaration_units(source)
        self.assertEqual(len(units), 1)
        self.assertEqual(source[units[0].start : units[0].end].count("}"), 2)


class SelfNameTests(unittest.TestCase):
    """A unit's own name in its header is not a call (review finding I4)."""

    def test_same_named_function_in_another_contract_is_not_pulled_in(self):
        source = "contract A { function f() public { a(); } }\n"
        source += "contract B { function f() public { b(); } }"
        context = representations(source)["with_context"][0]
        self.assertNotIn("b();", context)
        self.assertNotIn("function f() public { b(); }", context)

    def test_old_style_unnamed_function_is_a_fallback_member(self):
        source = "contract C { function() external {} }"
        members = top_members(source, contract_ranges(source)[0])
        self.assertEqual([m["name"] for m in members], ["fallback"])


if __name__ == "__main__":
    unittest.main()


class DeclarationSiteTests(unittest.TestCase):
    """Only the declaration's own name is skipped; real same-name calls still count."""

    def test_super_call_to_the_base_function_is_context(self):
        source = "contract A { function f() public virtual { a(); } }\n"
        source += "contract B is A { function f() public override { super.f(); } }"
        context = representations(source)["with_context"][1]
        self.assertIn("function f() public virtual { a(); }", context)

    def test_this_call_and_cross_contract_call_still_count(self):
        source = "contract A { function f() public { this.f(); } }\n"
        source += "contract B { function g() public { A(addr).f(); } }"
        contexts = representations(source)["with_context"]
        self.assertEqual(len(contexts[0].split("function f()")), 2)
        self.assertIn("function f() public { this.f(); }", contexts[1])
