import tkinter as tk
import unittest
from datetime import date
from date_entry import DateEntry, MASK, display_date, parse_date, default_period


class DateEntryTests(unittest.TestCase):
    def test_default_period(self):
        self.assertEqual(default_period(date(2026, 12, 20)), (date(2025, 12, 20), date(2026, 12, 20)))
        self.assertEqual(default_period(date(2024, 2, 29)), (date(2023, 2, 28), date(2024, 2, 29)))

    def test_dates(self):
        self.assertEqual(display_date(None), MASK)
        self.assertIsNone(parse_date(MASK))
        self.assertEqual(parse_date('29.02.2024'), date(2024, 2, 29))
        self.assertEqual(display_date(date(2026, 12, 20)), '20.12.2026')
        for value in ('29.02.2025', '31.13.2024', '12.__.____'):
            with self.assertRaises(ValueError): parse_date(value)

    def test_masked_edit(self):
        root = tk.Tk()
        root.withdraw()
        try:
            entry = DateEntry(root)
            entry.icursor(0)
            for digit in '20122026': entry.replace(digit)
            self.assertEqual(entry.get(), '20.12.2026')
            entry.selection_range(0, 'end')
            entry.replace()
            self.assertEqual(entry.get(), MASK)
            entry.icursor(0)
            entry.replace('1')
            entry.replace(backward=True)
            self.assertEqual(entry.get(), MASK)
        finally:
            root.destroy()
