import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from ycore import Parser, lex
from ir import lower_to_ir
from cfg import lower_to_cfg
from ssa import convert_to_ssa
from machine_lowering import lower_ssa_to_machine
from machine_ir import verify_machine_function


class MachineLoweringTests(unittest.TestCase):
    def lower(self, source, function_index=None):
        program = lower_to_cfg(lower_to_ir(Parser(lex(source)).parse()))
        cfg = program.entry if function_index is None else program.functions[function_index]
        ssa = convert_to_ssa(cfg)
        return cfg, lower_ssa_to_machine(cfg, ssa)

    def test_lowers_constants_arithmetic_and_print_call(self):
        _, machine = self.lower("let answer = 6 * 7; print(answer);")
        instructions = [item for block in machine.blocks for item in block.instructions]
        self.assertTrue(any(item.opcode == "mul" for item in instructions))
        self.assertTrue(any(item.opcode == "call" and item.operands[0] == "print"
                            for item in instructions))
        verify_machine_function(machine)

    def test_lowers_string_concatenation(self):
        _, machine = self.lower('let greeting = "hello" + " Y"; print(greeting);')
        self.assertTrue(any(item.opcode == "concat" for block in machine.blocks
                            for item in block.instructions))

    def test_lowers_function_parameters_and_return(self):
        _, machine = self.lower("fn increment(x: i32) -> i32 { return x + 1; }", 0)
        self.assertEqual(len(machine.params), 1)
        self.assertTrue(any(block.terminator.opcode == "return" and
                            block.terminator.operands for block in machine.blocks))

    def test_preserves_branch_phi_nodes(self):
        _, machine = self.lower(
            "var x = 0; if (true) { x = 1; } else { x = 2; } print(x);"
        )
        phis = [phi for block in machine.blocks for phi in block.phis]
        self.assertTrue(phis)
        self.assertEqual(len(phis[0].incoming), 2)

    def test_preserves_loop_carried_phi_nodes(self):
        _, machine = self.lower("var x = 0; while (x < 3) { x = x + 1; } print(x);")
        self.assertTrue(any(block.phis for block in machine.blocks))
        self.assertTrue(any(block.terminator.opcode == "branch" for block in machine.blocks))

    def test_rejects_short_circuit_expression_until_cfg_expansion(self):
        from machine_ir import MachineIRError
        with self.assertRaisesRegex(MachineIRError, "short-circuit"):
            self.lower("let flag = true && false; print(flag);")

    def test_rejects_unsupported_array_values(self):
        with self.assertRaises(Exception):
            self.lower("let xs = [1, 2]; print(1);")


if __name__ == "__main__":
    unittest.main()
