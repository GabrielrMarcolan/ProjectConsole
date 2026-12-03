import os
import sys
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPointF
from PySide6.QtWidgets import QApplication

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))

from qt_map import TerritoryMapCanvas


class QtMapTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.application = QApplication.instance() or QApplication([])

    def setUp(self):
        self.map = TerritoryMapCanvas(admin=True)
        self.map.set_plots([{
            "id": 7,
            "name": "North Sector",
            "owner": "LSH",
            "actual_owner": "LSH",
            "polygon": [(10, 10), (100, 10), (100, 100), (10, 100)],
            "mission": None,
        }])

    def test_map_loads_shared_image_and_selects_plot_by_map_coordinate(self):
        selected = []
        self.map.plotSelected.connect(selected.append)

        self.map._select_at(QPointF(50, 50))

        # 11.0.0 Phase 2: the image comes from the database (set_map_image).
        from qt_map import map_image_path
        self.map.set_map_image(map_image_path().read_bytes())
        self.assertEqual(self.map.map_image_pixmap().size().width(), 1374)
        self.assertEqual(selected, [7])
        self.assertEqual(self.map.selected_plot_id, 7)

    def test_clicking_outside_a_plot_clears_the_selection(self):
        selected = []
        self.map.plotSelected.connect(selected.append)
        self.map._select_at(QPointF(50, 50))
        self.map._select_at(QPointF(200, 200))

        self.assertEqual(selected, [7, None])
        self.assertIsNone(self.map.selected_plot_id)

    def test_administrator_can_start_and_edit_a_boundary(self):
        self.map.start_drawing()
        self.map.draw_points.extend([(20, 20), (120, 20), (120, 120)])
        self.map._render_draft()
        self.assertEqual(len(self.map.draw_points), 3)

        self.map.edit_boundary(self.map.plots[0])
        self.assertEqual(len(self.map.draw_points), 4)
        self.assertEqual(self.map._nearest_vertex(QPointF(10, 10)), 0)

        self.map.cancel_drawing()
        self.assertFalse(self.map.drawing)
        self.assertEqual(self.map.draw_points, [])

    def test_non_administrator_cannot_enter_map_edit_mode(self):
        viewer = TerritoryMapCanvas(admin=False)

        with self.assertRaises(PermissionError):
            viewer.start_drawing()


if __name__ == "__main__":
    unittest.main()
