"""Exercise the bundled project through the assessment and calculation dialogs."""

import json
from contextlib import chdir
from pathlib import Path
from shutil import copytree
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from PyQt5.QtWidgets import QApplication, QDialog, QWidget

from material_import_dialog import MaterialImportDialog
from tool import CalculationDialog, Config, InfoDialog, MaterialParameterAssessmentDialog, SelectionDialog


ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "example/cable_clamp_assembly_1_structure.json"
RECOVERY = "incineration_for_energy_recovery"


class CableClampExampleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / EXAMPLE.name
        self.path.write_bytes(EXAMPLE.read_bytes())
        self.config = Config()
        self.enterContext(patch("tool.QMessageBox.information"))
        for level in ("warning", "critical"):
            self.enterContext(patch(f"tool.QMessageBox.{level}", side_effect=self.fail_on_message))

    def fail_on_message(self, parent, title, message, *args):
        self.fail(f"{title}: {message}")

    def test_incomplete_alternative_material_does_not_block_calculation(self):
        project = json.loads(self.path.read_bytes())
        calc = CalculationDialog(project, str(self.path), self.config)
        self.addCleanup(calc.close)
        calc.start_calculation()
        original_mass_score = calc.parameter_total_mass
        recovery = calc.parameter_incineration_for_energy_recovery

        # PP is a lighter reference for the clamp, not a part in the project.
        calc.material_data["PP"]["density [kg/mm^3]"] = None
        calc.start_calculation()
        self.assertIn("All calculations completed successfully", calc.status_bar.text())
        self.assertIn("PP", calc.status_bar.text())
        self.assertGreater(calc.parameter_total_mass, original_mass_score)
        self.assertEqual(calc.parameter_total_mass, 1.0)
        self.assertEqual(calc.parameter_incineration_for_energy_recovery, recovery)
        self.assertEqual(len(calc.r_strategy_scores), 10)

    def test_no_valid_reference_density_leaves_mass_score_unavailable(self):
        calc = CalculationDialog(json.loads(self.path.read_bytes()), str(self.path), self.config)
        self.addCleanup(calc.close)
        for material in calc.material_data.values():
            material["density [kg/mm^3]"] = None
        calc.start_calculation()
        self.assertIn("All calculations completed successfully", calc.status_bar.text())
        self.assertIsNone(calc.all_parameters["parameter_total_mass"])
        self.assertIsNone(calc.goal_scores["Reduction of mass"])
        self.assertEqual(len(calc.r_strategy_scores), 10)

    def test_packaged_calculation_reads_data_beside_executable(self):
        package = self.path.parent / "release"
        data_dir = copytree(ROOT / "app_data", package / "app_data")
        # Launch from a different directory with its own conflicting catalogue.
        other = self.path.parent / "app_data"
        other.mkdir()
        (other / "materials_validation.json").write_text('{"materials": {}}')
        with chdir(self.path.parent), patch("sys.frozen", True, create=True), \
                patch("sys.executable", str(package / "circular_designer.exe")):
            config = Config()
            self.assertEqual(Path(config.materials_json), data_dir / "materials_validation.json")
            self.assertEqual(config.joining_connections_json, ROOT / "joining_connections.json")
            parent = QWidget()
            self.addCleanup(parent.close)
            parent.materials_json = config.materials_json
            importer = MaterialImportDialog(parent)
            self.addCleanup(importer.close)
            self.assertEqual(Path(importer.materials_db_path_edit.text()), config.materials_json)
            calc = CalculationDialog(json.loads(self.path.read_bytes()), str(self.path), config)
            self.addCleanup(calc.close)
            calc.start_calculation()
            self.assertIn("All calculations completed successfully", calc.status_bar.text())
            self.assertAlmostEqual(calc.parameter_total_mass, 0.95929203539823)

    def test_example_still_calculates_after_saving_every_part(self):
        project = json.loads(self.path.read_bytes())
        root = project["data"][0]
        self.assertAlmostEqual(root["mass [kg]"], sum(p["mass [kg]"] for p in root["components"]))
        selection = SelectionDialog(project, str(self.path), self.config)
        self.addCleanup(selection.close)
        self.assertEqual(selection.get_unassessed_components(), [])
        for index, part in enumerate(root["components"]):
            with self.subTest(part=part["name"]):
                saved = part["material_parameters"][part["material"]]
                self.assertIs(saved[RECOVERY], part["material"] == "PLASTIC_PA66")
                current = selection.structure["data"][0]["components"][index]
                editor = InfoDialog(current, selection.structure, str(self.path), self.config)
                self.addCleanup(editor.close)
                self.assertEqual(editor.get_checked_items_from_tree(editor.classification_tree),
                                 [part["basic_parameters"]["classification"]])
                editor.save_data()
                self.assertEqual(editor.result(), QDialog.Accepted)
                selection.update_structure_data()
                updated = selection.structure["data"][0]["components"][index]
                self.assertEqual(updated["material_parameters"][part["material"]], saved)

        selection.on_ok_clicked()
        self.assertEqual(selection.result(), QDialog.Accepted)
        data = json.loads(self.path.read_bytes())
        self.assertEqual(data["classification"], "Two-Part Cable Clamp Assembly")
        calculation = CalculationDialog(data, str(self.path), self.config)
        self.addCleanup(calculation.close)
        calculation.start_calculation()
        self.assertEqual(calculation.number_of_components, 10)
        self.assertEqual(calculation.number_of_joining_connections, 2)
        pa66_mass = sum(part["mass [kg]"] for part in root["components"]
                        if part["material"] == "PLASTIC_PA66")
        self.assertAlmostEqual(calculation.all_parameters[f"parameter_{RECOVERY}"],
                               pa66_mass / root["total mass [kg]"])
        self.assertEqual(set(calculation.r_strategy_scores), {f"R{i}" for i in range(10)})

    def test_older_assessment_can_fill_missing_recovery_without_losing_saved_values(self):
        catalogue = json.loads(self.config.materials_json.read_bytes())
        catalogue["materials"]["PLASTIC_PA66"][RECOVERY] = False
        self.config.materials_json = self.path.with_name("materials.json")
        self.config.materials_json.write_text(json.dumps(catalogue))
        project = json.loads(self.path.read_bytes())
        part = project["data"][0]["components"][0]
        key = part["material"]
        part["material_parameters"][key] = {"recycling_percentage": 42}
        editor = InfoDialog(part, project, str(self.path), self.config)
        self.addCleanup(editor.close)
        self.assertTrue(editor.assess_material_button.isEnabled())
        with patch.object(MaterialParameterAssessmentDialog, "exec", return_value=QDialog.Accepted):
            editor.assess_material_button.click()
        editor.save_data()
        saved = json.loads(self.path.read_bytes())["data"][0]["components"][0]
        assessment = saved["material_parameters"][key]
        self.assertEqual(assessment["recycling_percentage"], 42)
        self.assertIs(assessment[RECOVERY], False)
