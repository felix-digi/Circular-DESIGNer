"""Nested assembly masses after project edits and on opening saved structures."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from PyQt5.QtWidgets import QApplication, QDialog, QMessageBox

from assembly_mass import accumulate_volume_and_mass
from tool import CalculationDialog, ProjectDialog, SelectionDialog


MASS = 'mass [kg]'
TOTAL = 'total mass [kg]'


def part(name, mass):
    return {'id': name, 'name': name, MASS: mass, TOTAL: mass,
            'volume [mm^3]': 1, 'components': [], 'assessed': True}


def group(name, *children):
    return {'id': name, 'name': name, MASS: 99, TOTAL: 100,
            'volume [mm^3]': 10, 'components': list(children)}


def panel():
    return group('Panel', group('Inner assembly', part('Sheet', 2), part('Bracket', 0.125)))


class MassAggregationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_subassembly_totals_propagate_to_root_after_mass_changes(self):
        assembly = panel()
        sheet = assembly['components'][0]['components'][0]
        # The supplied panel includes a saved part mass that differs from
        # volume times density. Aggregation uses the saved part mass.
        sheet['density [kg/mm^3]'] = 3
        root = group('Root', assembly, part('Latch', 0.5))
        for sheet_mass in (2, 0.25, 0):
            with self.subTest(sheet_mass=sheet_mass):
                sheet[MASS] = sheet_mass
                _, mass = accumulate_volume_and_mass(root)
                self.assertEqual(mass, sheet_mass + 0.625)
                self.assertEqual(root[TOTAL], mass)
                for node in (assembly, assembly['components'][0]):
                    self.assertEqual(node[TOTAL], sheet_mass + 0.125)
                    self.assertEqual(node[MASS], node[TOTAL])

    def test_legacy_leaf_totals_zero_and_unknown(self):
        legacy = part('Legacy', None)
        legacy[TOTAL] = 0.75
        unknown = part('Unknown', None)
        zero = part('Zero', 0)
        zero[TOTAL] = 20
        root = group('Root', legacy, unknown, zero)
        accumulate_volume_and_mass(root)
        self.assertEqual(root[TOTAL], 0.75)
        self.assertEqual(zero[TOTAL], 0)
        self.assertIsNone(unknown[TOTAL])
        root['components'] = [unknown]
        accumulate_volume_and_mass(root)
        self.assertIsNone(root[TOTAL])

    def test_assigned_assembly_density_is_a_fallback_for_unknown_child_masses(self):
        child = part('Sheet', None)
        panel = group('Panel', child)
        panel['density [kg/mm^3]'] = 3
        root = group('Root', panel)
        for measured, expected in ((None, 3), (0.25, 0.25), (0, 0)):
            with self.subTest(measured=measured):
                child[MASS] = measured
                accumulate_volume_and_mass(root)
                self.assertEqual(panel[MASS], 3)
                self.assertEqual(panel[TOTAL], expected)
                self.assertEqual(root[TOTAL], expected)

    def test_project_edits_refresh_tree_and_saved_ancestors(self):
        with TemporaryDirectory() as directory:
            dialog = ProjectDialog()
            self.addCleanup(dialog.close)
            dialog.project_name_input.setText(str(Path(directory) / 'project'))
            dialog.version_input.setText('1')
            dialog.complete_structure = [group('Root', group('Panel', part('Sheet', 2)), part('Latch', 0.5))]
            dialog.populate()
            self.enterContext(patch('tool.QMessageBox.information'))
            self.enterContext(patch('tool.QMessageBox.question', return_value=QMessageBox.Yes))
            with patch('tool.AddComponentDialog') as form:
                form.return_value.exec_.return_value = QDialog.Accepted
                form.return_value.get_data.return_value = dict(part('Bracket', 0.125), assigned_assembly='Panel')
                dialog.add_component()
            root_item = dialog.tree.topLevelItem(0)
            self.assertEqual(float(root_item.text(5)), 2.625)
            dialog.tree.setCurrentItem(root_item.child(0).child(0))
            with patch('tool.EditComponentDialog') as form:
                form.return_value.exec.return_value = QDialog.Accepted
                form.return_value.get_data.return_value = {MASS: 0.25, TOTAL: 0.25}
                dialog.edit_component()
            self.assertEqual(float(dialog.tree.topLevelItem(0).text(5)), 0.875)
            for name, expected in (('Bracket', 0.75), ('Sheet', 0.5)):
                panel_item = dialog.tree.topLevelItem(0).child(0)
                child = next(panel_item.child(i) for i in range(panel_item.childCount())
                             if panel_item.child(i).text(0) == name)
                dialog.tree.setCurrentItem(child)
                dialog.delete_component()
                self.assertEqual(float(dialog.tree.topLevelItem(0).text(5)), expected)
                saved = json.loads(Path(dialog.output_path).read_text())
                self.assertEqual(saved['data'][0][TOTAL], expected)

    def test_existing_assessed_project_is_saved_with_corrected_totals(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'project.json'
            hierarchy = Path(directory) / 'classification.json'
            hierarchy.write_text('{}')
            data = {'data': [group('Root', panel())], 'project_name': 'Test'}
            data['data'][0]['components'][0]['disassembly_parameters'] = {'custom': 'keep'}
            path.write_text(json.dumps(data))
            config = SimpleNamespace(classification_json=str(hierarchy), joining_connections_json='')
            dialog = SelectionDialog(json.loads(path.read_text()), str(path), config)
            self.addCleanup(dialog.close)
            with patch('tool.QMessageBox.information'):
                dialog.on_ok_clicked()
            saved = json.loads(path.read_text())
            self.assertEqual(saved['data'][0][TOTAL], 2.125)
            saved_panel = saved['data'][0]['components'][0]
            self.assertEqual(saved_panel['disassembly_parameters'], {'custom': 'keep'})
            self.assertTrue(saved_panel['components'][0]['components'][0]['assessed'])

    def test_result_uses_first_assemblys_current_part_masses(self):
        root = group('Root', panel(), part('Latch', 0.5))
        calculation = SimpleNamespace(data={'data': [root, group('Other', part('Extra', 20))]})
        mass, _ = CalculationDialog.calculate_main_assembly_mass_and_volume(calculation)
        self.assertEqual(mass, 2.625)


if __name__ == '__main__':
    unittest.main()
