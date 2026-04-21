import sys
import json
import os
from PyQt6.QtWidgets import (
    QApplication,
    QMainWindow,
    QTableWidget,
    QPushButton,
    QVBoxLayout,
    QHBoxLayout,
    QWidget,
    QLabel,
    QLineEdit,
    QComboBox,
    QHeaderView,
    QSizePolicy,
    QTableWidgetItem,
    QFileDialog,
    QFrame,
    QDateEdit,
)
from PyQt6.QtCore import Qt, QThread, pyqtSignal, QDate
from PyQt6.QtGui import QBrush, QColor, QIntValidator
from data import Employee, ShiftRequirement, DayRequirement
from datetime import datetime
from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import inch

# Constants
SAVE_FILE = "data.json"
DAYS = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"]
ROLES = ["N/A", "Head", "Lead (Head)", "Lead", "Server", "Runner", "Hostess", "Trainee"]
SERVER_ROLES = {"Head", "Lead (Head)", "Lead", "Server"}
GENDERS = ["M", "F", "Other", "N/A"]

ROLE_COLORS = {
    "Head": (255, 200, 200),  # soft red
    "Lead (Head)": (200, 200, 255),  # soft blue
    "Lead": (200, 200, 255),  # soft blue
    "Server": (200, 255, 200),  # soft green
    "Runner": (255, 255, 200),  # soft yellow
    "Hostess": (255, 220, 230),  # soft pink
    "Trainee": (255, 255, 250),  # soft white
    "N/A": (255, 255, 255),  # white
}

SHIFT_COLORS = {
    "Off": (151, 151, 151),  # light gray
    "Off (Designated)": (100, 100, 100),  # dark gray
    "Lunch": (255, 200, 124),  # light orange
    "Lunch (Lead)": (200, 200, 255),  # light blue
    "Lunch*": (255, 160, 84),  # dark orange
    "Dinner": (216, 191, 216),  # light purple
    "Dinner (Head)": (255, 200, 200),  # light red
    "Dinner (Swing)": (255, 140, 0),  # darker orange
    "Dinner*": (186, 161, 186),  # dark purple
    "Both": (144, 238, 144),  # light green
}


class TableComboBox(QComboBox):
    """ComboBox that ignores wheel and arrow key events"""

    def wheelEvent(self, event):
        event.ignore()

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Up, Qt.Key.Key_Down):
            event.ignore()
        else:
            super().keyPressEvent(event)


class ColoredComboBox(QComboBox):
    """ComboBox with dynamic background colors based on selection"""

    def __init__(self, color_map=None):
        super().__init__()
        self.color_map = color_map or {}
        self.currentTextChanged.connect(self.update_color)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def update_color(self, text):
        if text in self.color_map:
            r, g, b = self.color_map[text]
            self.setStyleSheet(f"background-color: rgb({r},{g},{b}); color: black;")
        else:
            self.setStyleSheet("")

    def wheelEvent(self, event):
        event.ignore()

    def keyPressEvent(self, event):
        if event.text().isalpha():
            super().keyPressEvent(event)
        elif event.key() in (
            Qt.Key.Key_Up,
            Qt.Key.Key_Down,
            Qt.Key.Key_Left,
            Qt.Key.Key_Right,
        ):
            event.ignore()
        else:
            super().keyPressEvent(event)

    def focusInEvent(self, event):
        text = self.currentText()
        border = "border: 3px solid blue;"
        if text in self.color_map:
            self.setStyleSheet(
                f"background-color: {self.color_map[text]}; color: black; {border}"
            )
        else:
            self.setStyleSheet(border)
        super().focusInEvent(event)

    def focusOutEvent(self, event):
        self.update_color(self.currentText())
        super().focusOutEvent(event)


class SchedulerThread(QThread):
    """Background thread for running the scheduling algorithm to prevent GIL contention"""

    finished = pyqtSignal(object)

    def __init__(self, employees, requirements, weights):
        super().__init__()
        self.employees = employees
        self.requirements = requirements
        self.weights = weights

    def run(self):
        try:
            import subprocess
            import pickle

            print("=== THREAD STARTED ===")
            print("=== LAUNCHING SUBPROCESS ===")

            data = {
                "employees": self.employees,
                "requirements": self.requirements,
                "weights": self.weights,
            }
            pickled_data = pickle.dumps(data)

            result = subprocess.run(
                [sys.executable, "solver_subprocess.py"],
                input=pickled_data,
                capture_output=True,
                text=False,
            )

            print(f"=== SUBPROCESS RETURNED: {result.returncode} ===")

            if result.returncode == 0:
                output = result.stdout.decode("utf-8", errors="ignore")
                print(f"Output was: {output[:2000]}")  # <-- add this
                print(
                    f"Stderr was: {result.stderr.decode('utf-8', errors='ignore')[:500]}"
                )
                json_marker = "===JSON_START==="
                json_start = output.find(json_marker)

                if json_start != -1:
                    json_text = output[json_start + len(json_marker) :].strip()
                    try:
                        json_data = json.loads(json_text)
                        self.finished.emit(json_data)
                    except json.JSONDecodeError as e:
                        print(f"=== JSON DECODE ERROR: {e} ===")
                        print(f"Attempted to parse: {json_text[:200]}...")
                        self.finished.emit(None)
                else:
                    print("No JSON marker found in output")
                    print(f"Output was: {output[:500]}")
                    self.finished.emit(None)
            else:
                print(
                    f"Subprocess error: {result.stderr.decode('utf-8', errors='ignore')}"
                )
                self.finished.emit(None)

        except Exception as e:
            print(f"=== THREAD ERROR: {e} ===")
            import traceback

            traceback.print_exc()
            self.finished.emit(None)


class MainWindow(QMainWindow):
    """Baseplate for user interface"""

    def __init__(self):
        super().__init__()
        self.setWindowTitle("Scheduler")
        self.resize(1200, 600)
        self._setup_ui()
        self._connect_signals()
        self.load_data()
        self.update_number_of_shifts()
        self.showMaximized()

    def _setup_ui(self):
        main_layout = QHBoxLayout()
        left_layout = QVBoxLayout()
        right_layout = QVBoxLayout()

        left_layout.addLayout(self._create_date_selector())
        left_layout.addLayout(self._create_weight_tuning_section())
        left_layout.addLayout(self._create_full_open_selector())
        left_layout.addLayout(self._create_number_of_shifts_table())
        left_layout.addLayout(self._create_availability_table())
        left_layout.addLayout(self._create_buttons())
        right_layout.addLayout(self._create_schedule_result_table())

        main_layout.addLayout(left_layout)
        main_layout.addLayout(right_layout)

        container = QWidget()
        container.setLayout(main_layout)
        self.setCentralWidget(container)

    def _create_date_selector(self):
        """Create the week start date selector widget"""
        layout = QVBoxLayout()

        label = QLabel("Schedule Week Starting")
        label.setStyleSheet("font-weight: bold;")

        date_layout = QHBoxLayout()
        date_layout.addStretch()

        self.week_start_date = QDateEdit()
        self.week_start_date.setCalendarPopup(True)
        self.week_start_date.setDisplayFormat("MMMM dd, yyyy (dddd)")
        self.week_start_date.setDate(self._get_next_sunday())
        self.week_start_date.setMinimumHeight(30)
        self.week_start_date.dateChanged.connect(self._validate_week_start)

        self.next_sunday_btn = QPushButton("Next Sunday")
        self.next_sunday_btn.clicked.connect(self._jump_to_next_sunday)
        self.next_sunday_btn.setMaximumWidth(100)

        self.date_warning_label = QLabel("")
        self.date_warning_label.setMinimumWidth(20)

        date_layout.addWidget(self.week_start_date)
        date_layout.addWidget(self.next_sunday_btn)
        date_layout.addWidget(self.date_warning_label)
        date_layout.addStretch()

        layout.addWidget(label, alignment=Qt.AlignmentFlag.AlignHCenter)
        layout.addLayout(date_layout)

        self._validate_week_start(self.week_start_date.date())

        return layout

    def _create_weight_tuning_section(self):
        """Create the optimization weights configuration widget"""
        layout = QVBoxLayout()
        label = QLabel("Optimization Weights")
        label.setStyleSheet("font-weight: bold;")

        self.weights_table = QTableWidget(1, 7)
        self.weights_table.setVerticalHeaderLabels(["Weight"])
        self.weights_table.setHorizontalHeaderLabels(
            [
                "Lead Lunch\nDistribution",
                "Shift\nBalance",
                "Seniority\nFairness",
                "Seniority\nBalance",
                "Clopen\nAvoidance",
                "Gender\nBalance",
                "",
            ]
        )

        tooltips = [
            "Balance lead servers across lunch shifts\nEnsures leads get required lunches\nPrefers full-open days\n\nRecommended: 30-100",
            "Maintains ideal dinner/lunch distribution\n(e.g., 5 days = 3 dinners, 2 lunches)\n\nRecommended: 40-100",
            "Gives senior staff priority for dinner shifts\n(Uses squared seniority for strong preference)\n\nRecommended: 20-50",
            "Balances average seniority across all shifts\n\nRecommended: 1-10",
            "Avoids clopenings\n(dinner followed by next day lunch)\n\nRecommended: 20-50",
            "Balances male/female distribution on server shifts\n\nRecommended: 1-15",
        ]

        for col, tooltip in enumerate(tooltips):
            item = self.weights_table.horizontalHeaderItem(col)
            if item:
                item.setToolTip(tooltip)

        self.weights_table.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
        )
        self.weights_table.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.Stretch
        )
        self.weights_table.verticalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.Stretch
        )
        self.weights_table.setFixedHeight(70)

        default_weights = [50, 60, 35, 2, 30, 5]
        self.weight_inputs = []
        for col, default in enumerate(default_weights):
            weight_input = QLineEdit(str(default))
            weight_input.setAlignment(Qt.AlignmentFlag.AlignCenter)
            weight_input.setValidator(QIntValidator(0, 500))
            self.weights_table.setCellWidget(0, col, weight_input)
            self.weight_inputs.append(weight_input)

        reset_btn = QPushButton("Reset")
        reset_btn.clicked.connect(self._reset_weights)
        self.weights_table.setCellWidget(0, 6, reset_btn)

        layout.addWidget(label, alignment=Qt.AlignmentFlag.AlignHCenter)
        layout.addWidget(self.weights_table)
        return layout

    def _create_full_open_selector(self):
        """Create the full-open day selector widget"""
        layout = QVBoxLayout()
        days_layout = QHBoxLayout()
        label = QLabel("Full-Open Selector")
        self.day_buttons = []

        for day in DAYS:
            btn = QPushButton(day)
            btn.setCheckable(True)
            self.day_buttons.append(btn)
            days_layout.addWidget(btn)

        layout.addWidget(label, alignment=Qt.AlignmentFlag.AlignHCenter)
        layout.addLayout(days_layout)
        return layout

    def _create_number_of_shifts_table(self):
        """Create the shift availability summary table"""
        layout = QVBoxLayout()
        label = QLabel("Number of Shifts")
        self.available_shifts_table = QTableWidget(4, 8)
        self.available_shifts_table.setHorizontalHeaderLabels(["Days"] + DAYS)
        self.available_shifts_table.setVerticalHeaderLabels(
            ["Servers", "Runners", "Hostesses", "Total"]
        )

        self.available_shifts_table.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
        )
        self.available_shifts_table.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.Stretch
        )
        self.available_shifts_table.verticalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.Stretch
        )

        row_height = self.available_shifts_table.verticalHeader().defaultSectionSize()
        total_height = (
            row_height * 4 + self.available_shifts_table.horizontalHeader().height()
        )
        self.available_shifts_table.setMaximumHeight(total_height)

        layout.addWidget(label, alignment=Qt.AlignmentFlag.AlignHCenter)
        layout.addWidget(self.available_shifts_table)
        return layout

    def _create_availability_table(self):
        """Create the employee availability table"""
        layout = QVBoxLayout()
        label = QLabel("Availability")
        self.availability_table = QTableWidget(0, 12)
        self.availability_table.setHorizontalHeaderLabels(
            ["Name", "Role", "Gender", "# of Days"] + DAYS + [""]
        )

        self.availability_table.verticalHeader().setSectionsMovable(True)
        self.availability_table.verticalHeader().setDragEnabled(True)
        self.availability_table.verticalHeader().setDragDropMode(
            QHeaderView.DragDropMode.InternalMove
        )

        header = self.availability_table.horizontalHeader()
        for col in range(11):
            header.setSectionResizeMode(col, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(11, QHeaderView.ResizeMode.Fixed)
        self.availability_table.setColumnWidth(11, 30)

        layout.addWidget(label, alignment=Qt.AlignmentFlag.AlignHCenter)
        layout.addWidget(self.availability_table)
        return layout

    def _create_buttons(self):
        """Create the action buttons"""
        layout = QVBoxLayout()
        self.add_employee_button = QPushButton("Add Employee")
        self.generate_schedule_button = QPushButton("Generate Schedule")
        layout.addWidget(self.add_employee_button)
        layout.addWidget(self.generate_schedule_button)
        return layout

    def _create_schedule_result_table(self):
        """Create the schedule result display table with controls"""
        layout = QVBoxLayout()
        label = QLabel("Schedule")
        self.schedule_result_table = QTableWidget(0, 8)
        self.schedule_result_table.setHorizontalHeaderLabels(["Name"] + DAYS)
        self.schedule_result_table.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.Stretch
        )
        self.schedule_result_table.installEventFilter(self)

        self.schedule_edited = False
        self.original_schedule = None

        button_layout = QHBoxLayout()
        self.save_schedule_button = QPushButton("Save Schedule")
        self.save_schedule_button.clicked.connect(self._save_edited_schedule)
        self.save_schedule_button.setEnabled(False)

        self.load_schedule_button = QPushButton("Load Schedule")
        self.load_schedule_button.clicked.connect(self._load_schedule)

        self.export_pdf_button = QPushButton("Export PDF")
        self.export_pdf_button.clicked.connect(self._export_schedule_pdf)
        self.export_pdf_button.setEnabled(False)

        button_layout.addWidget(self.save_schedule_button)
        button_layout.addWidget(self.load_schedule_button)
        button_layout.addWidget(self.export_pdf_button)

        log_header = QHBoxLayout()
        log_title = QLabel("Log")
        log_title.setStyleSheet("font-weight: bold;")

        self.toggle_log_button = QPushButton("▼ Hide")
        self.toggle_log_button.setMaximumWidth(80)
        self.toggle_log_button.clicked.connect(self._toggle_log_visibility)

        log_header.addWidget(log_title)
        log_header.addStretch()
        log_header.addWidget(self.toggle_log_button)

        self.log_frame = QFrame()
        log_frame_layout = QVBoxLayout()
        log_frame_layout.setContentsMargins(0, 0, 0, 0)

        self.schedule_log_label = QLabel("No schedule generated yet.")
        self.schedule_log_label.setWordWrap(True)
        self.schedule_log_label.setAlignment(
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop
        )
        self.schedule_log_label.setMinimumHeight(60)
        self.schedule_log_label.setFrameStyle(
            QFrame.Shape.StyledPanel | QFrame.Shadow.Sunken
        )

        log_frame_layout.addWidget(self.schedule_log_label)
        self.log_frame.setLayout(log_frame_layout)

        layout.addWidget(label, alignment=Qt.AlignmentFlag.AlignHCenter)
        layout.addWidget(self.schedule_result_table)
        layout.addLayout(button_layout)
        layout.addLayout(log_header)
        layout.addWidget(self.log_frame)
        return layout

    def _connect_signals(self):
        """Connect all UI signals to their handlers"""
        self.add_employee_button.clicked.connect(self._add_employee)
        self.generate_schedule_button.clicked.connect(self._generate_schedule)
        self.availability_table.verticalHeader().sectionMoved.connect(
            self._on_row_moved
        )
        for btn in self.day_buttons:
            btn.toggled.connect(self.update_number_of_shifts)

    def eventFilter(self, obj, event):
        """Handle keyboard navigation in schedule table"""
        if obj == self.schedule_result_table and event.type() == event.Type.KeyPress:
            if event.key() in (
                Qt.Key.Key_Up,
                Qt.Key.Key_Down,
                Qt.Key.Key_Left,
                Qt.Key.Key_Right,
            ):
                current_row = self.schedule_result_table.currentRow()
                current_col = self.schedule_result_table.currentColumn()

                new_row, new_col = current_row, current_col

                if event.key() == Qt.Key.Key_Up:
                    new_row = max(0, current_row - 1)
                elif event.key() == Qt.Key.Key_Down:
                    new_row = min(
                        self.schedule_result_table.rowCount() - 1, current_row + 1
                    )
                elif event.key() == Qt.Key.Key_Left:
                    new_col = max(1, current_col - 1)
                elif event.key() == Qt.Key.Key_Right:
                    new_col = min(7, current_col + 1)

                self.schedule_result_table.setCurrentCell(new_row, new_col)
                widget = self.schedule_result_table.cellWidget(new_row, new_col)
                if widget:
                    widget.setFocus()

                return True

        return super().eventFilter(obj, event)

    def _get_next_sunday(self):
        """Calculate the next Sunday from today"""
        today = QDate.currentDate()
        days_until_sunday = (7 - today.dayOfWeek()) % 7
        if days_until_sunday == 0:
            days_until_sunday = 7
        return today.addDays(days_until_sunday)

    def _get_week_dates(self, start_date):
        """Get list of dates for the week starting from start_date"""
        return [start_date.addDays(i) for i in range(7)]

    def _validate_week_start(self, date):
        """Validate that selected date is a Sunday"""
        if date.dayOfWeek() != 7:
            day_name = date.toString("dddd")
            self.date_warning_label.setText("!")
            self.date_warning_label.setStyleSheet(
                "color: red; font-weight: bold; font-size: 16px;"
            )
            self.date_warning_label.setToolTip(f"Warning: {day_name} is not a Sunday!")
        else:
            self.date_warning_label.setText("")
            self.date_warning_label.setStyleSheet("")
            self.date_warning_label.setToolTip("Valid Sunday selected")

    def _jump_to_next_sunday(self):
        """Set date picker to next Sunday"""
        self.week_start_date.setDate(self._get_next_sunday())

    def _reset_weights(self):
        """Reset optimization weights to defaults"""
        default_weights = [50, 60, 35, 2, 30, 5]
        for weight_input, default in zip(self.weight_inputs, default_weights):
            weight_input.setText(str(default))

    def _toggle_log_visibility(self):
        """Toggle log panel visibility"""
        if self.log_frame.isVisible():
            self.log_frame.hide()
            self.toggle_log_button.setText("▶ Show")
        else:
            self.log_frame.show()
            self.toggle_log_button.setText("▼ Hide")

    def _get_weights(self):
        """Extract current weight values from UI"""
        return {
            "lead_lunch_fairness": int(self.weight_inputs[0].text() or 0),
            "shift_distribution_base": int(self.weight_inputs[1].text() or 0),
            "shift_distribution_seniority": int(self.weight_inputs[2].text() or 0),
            "seniority_balance": int(self.weight_inputs[3].text() or 0),
            "clopening": int(self.weight_inputs[4].text() or 0),
            "gender_balance": int(self.weight_inputs[5].text() or 0),
        }

    def _add_employee(self):
        """Add a new empty employee row"""
        row_position = self.availability_table.rowCount()
        self._insert_employee_row(
            row_position,
            {
                "name": "",
                "role": "N/A",
                "gender": "N/A",
                "days": 0,
                "availability": {day: "Off" for day in DAYS},
            },
        )

    def _insert_employee_row(self, row_position, emp_data):
        """Insert an employee row with given data"""
        self.availability_table.insertRow(row_position)

        name_edit = QLineEdit(emp_data.get("name", ""))
        self.availability_table.setCellWidget(row_position, 0, name_edit)

        role_combo = ColoredComboBox(ROLE_COLORS)
        role_combo.addItems(ROLES)
        role_combo.setCurrentText(emp_data.get("role", "N/A"))
        role_combo.update_color(emp_data.get("role", "N/A"))
        role_combo.currentTextChanged.connect(self.update_number_of_shifts)
        self.availability_table.setCellWidget(row_position, 1, role_combo)

        gender_combo = TableComboBox()
        gender_combo.addItems(GENDERS)
        gender_combo.setCurrentText(emp_data.get("gender", "N/A"))
        self.availability_table.setCellWidget(row_position, 2, gender_combo)

        days_combo = TableComboBox()
        days_combo.addItems([str(i) for i in range(8)])
        days_combo.setCurrentText(str(emp_data.get("days", 0)))
        days_combo.currentTextChanged.connect(self.update_number_of_shifts)
        self.availability_table.setCellWidget(row_position, 3, days_combo)

        for col, day in enumerate(DAYS, start=4):
            day_combo = ColoredComboBox(SHIFT_COLORS)
            day_combo.addItems(["Off", "Lunch", "Lunch*", "Dinner", "Dinner*", "Both"])
            saved_value = emp_data.get("availability", {}).get(day, "Off")
            day_combo.setCurrentText(saved_value)
            day_combo.update_color(saved_value)
            day_combo.currentTextChanged.connect(self.update_number_of_shifts)
            self.availability_table.setCellWidget(row_position, col, day_combo)

        remove_btn = QPushButton("X")
        remove_btn.setFixedWidth(30)
        remove_btn.clicked.connect(lambda _, btn=remove_btn: self._remove_employee(btn))
        self.availability_table.setCellWidget(row_position, 11, remove_btn)

    def _remove_employee(self, btn):
        """Remove employee row associated with button"""
        for row in range(self.availability_table.rowCount()):
            if self.availability_table.cellWidget(row, 11) is btn:
                self.availability_table.removeRow(row)
                self.update_number_of_shifts()
                break

    def _on_row_moved(self, logicalIndex, oldVisualIndex, newVisualIndex):
        """Handle employee row reordering"""
        self.availability_table.verticalHeader().sectionMoved.disconnect(
            self._on_row_moved
        )

        all_rows_data = []
        for row in range(self.availability_table.rowCount()):
            visual_row = self.availability_table.verticalHeader().visualIndex(row)
            row_data = self._get_employee_row_data(row)
            row_data["visual_index"] = visual_row
            all_rows_data.append(row_data)

        all_rows_data.sort(key=lambda x: x["visual_index"])
        self.availability_table.setRowCount(0)

        for row_data in all_rows_data:
            self._insert_employee_row(self.availability_table.rowCount(), row_data)

        for i in range(self.availability_table.rowCount()):
            self.availability_table.verticalHeader().moveSection(
                self.availability_table.verticalHeader().visualIndex(i), i
            )

        self.availability_table.verticalHeader().sectionMoved.connect(
            self._on_row_moved
        )
        self.update_number_of_shifts()

    def _get_employee_row_data(self, row):
        """Extract employee data from table row"""
        return {
            "name": self.availability_table.cellWidget(row, 0).text(),
            "role": self.availability_table.cellWidget(row, 1).currentText(),
            "gender": self.availability_table.cellWidget(row, 2).currentText(),
            "days": int(self.availability_table.cellWidget(row, 3).currentText()),
            "availability": {
                day: self.availability_table.cellWidget(row, col).currentText()
                for col, day in enumerate(DAYS, start=4)
            },
        }

    def _collect_employees(self):
        """Collect all employee data from availability table"""
        employees = []
        for row in range(self.availability_table.rowCount()):
            emp_data = self._get_employee_row_data(row)
            employees.append(
                Employee(
                    emp_data["name"],
                    emp_data["role"],
                    emp_data["gender"],
                    emp_data["days"],
                    emp_data["availability"],
                )
            )
        return employees

    def _collect_shift_requirements(self):
        """Build shift requirements based on full-open day selections"""
        requirements = {}
        for i, day in enumerate(DAYS):
            if self.day_buttons[i].isChecked():
                requirements[day] = DayRequirement(
                    lunch=ShiftRequirement(servers=7, runners=2, hostesses=2),
                    dinner=ShiftRequirement(servers=7, runners=2, hostesses=2),
                )
            else:
                requirements[day] = DayRequirement(
                    lunch=ShiftRequirement(servers=4, runners=1, hostesses=1),
                    dinner=ShiftRequirement(servers=7, runners=2, hostesses=2),
                )
        return requirements

    def update_number_of_shifts(self):
        """Update the shift availability summary table"""
        employees = self._collect_employees()
        requirements = self._collect_shift_requirements()

        daily_available = {"Servers": [0] * 7, "Runners": [0] * 7, "Hostesses": [0] * 7}
        role_day_totals = {"Servers": 0, "Runners": 0, "Hostesses": 0}

        for emp in employees:
            if emp.role == "Trainee":
                continue

            if emp.role in SERVER_ROLES:
                role_key = "Servers"
            elif emp.role == "Runner":
                role_key = "Runners"
            elif emp.role == "Hostess":
                role_key = "Hostesses"
            else:
                continue

            role_day_totals[role_key] += emp.max_days
            for day_index, day in enumerate(DAYS):
                if emp.availability[day] != "Off":
                    daily_available[role_key][day_index] += 1

        role_map = ["Servers", "Runners", "Hostesses"]
        for row, role in enumerate(role_map):
            for col, day in enumerate(DAYS):
                available = daily_available[role][col]
                day_req = requirements[day]
                needed = getattr(day_req.lunch, role.lower()) + getattr(
                    day_req.dinner, role.lower()
                )

                item = QTableWidgetItem(f"{available} / {needed}")
                item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                if available < needed:
                    item.setForeground(QBrush(Qt.GlobalColor.red))
                self.available_shifts_table.setItem(row, col + 1, item)

            available_days = role_day_totals[role]
            required_days = sum(
                getattr(requirements[day].lunch, role.lower())
                + getattr(requirements[day].dinner, role.lower())
                for day in DAYS
            )

            total_item = QTableWidgetItem(f"{available_days} / {required_days}")
            total_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            if available_days < required_days:
                total_item.setForeground(QBrush(Qt.GlobalColor.red))
            self.available_shifts_table.setItem(row, 0, total_item)

        for col in range(8):
            total_available = sum(
                int(
                    self.available_shifts_table.item(row, col)
                    .text()
                    .split("/")[0]
                    .strip()
                )
                for row in range(3)
                if self.available_shifts_table.item(row, col)
            )

            total_needed = sum(
                int(
                    self.available_shifts_table.item(row, col)
                    .text()
                    .split("/")[1]
                    .strip()
                )
                for row in range(3)
                if self.available_shifts_table.item(row, col)
                and "/" in self.available_shifts_table.item(row, col).text()
            )

            text = (
                f"{total_available} / {total_needed}"
                if total_needed > 0
                else str(total_available)
            )
            total_item = QTableWidgetItem(text)
            total_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            font = total_item.font()
            font.setBold(True)
            total_item.setFont(font)

            if total_needed > 0 and total_available < total_needed:
                total_item.setForeground(QBrush(Qt.GlobalColor.red))

            self.available_shifts_table.setItem(3, col, total_item)

    def _generate_schedule(self):
        """Start the schedule generation process"""
        try:
            employees = self._collect_employees()
            requirements = self._collect_shift_requirements()
            weights = self._get_weights()

            self.generate_schedule_button.setEnabled(False)
            self.generate_schedule_button.setText("Generating...")

            self.scheduler_thread = SchedulerThread(employees, requirements, weights)
            self.scheduler_thread.finished.connect(self._on_schedule_finished)
            self.scheduler_thread.start()

        except Exception as e:
            print(f"ERROR: {e}")
            import traceback

            traceback.print_exc()
            self.generate_schedule_button.setEnabled(True)
            self.generate_schedule_button.setText("Generate Schedule")

    def _on_schedule_finished(self, result):
        """Handle schedule generation completion"""
        print("=== CALLBACK RECEIVED ===")
        self.generate_schedule_button.setEnabled(True)
        self.generate_schedule_button.setText("Generate Schedule")

        if not result or not isinstance(result, dict):
            self.schedule_log_label.setText(
                "ERROR: Failed to generate schedule. Check console for details."
            )
            return

        if result.get("diagnostics"):
            error_msg = "=== SCHEDULING IMPOSSIBLE ===\n\n"
            error_msg += "The following issues prevent schedule generation:\n\n"
            error_msg += "\n".join(f"- {issue}" for issue in result["diagnostics"])
            error_msg += "\n\nPlease fix these issues and try again."
            self.schedule_log_label.setText(error_msg)
            return

        if result.get("schedule"):
            print("Schedule generated successfully!")
            self._display_schedule(result["schedule"])
            self._update_log(result["schedule"])
        else:
            self.schedule_log_label.setText(
                "ERROR: Solver could not find a valid schedule.\n"
                "All diagnostics passed but optimization failed.\n"
                "Try adjusting weights or availability."
            )

    def _display_schedule(self, schedule):
        """Display generated schedule in results table"""
        self.schedule_result_table.setRowCount(0)
        employees = self._collect_employees()

        try:
            self.schedule_result_table.itemChanged.disconnect()
        except:
            pass

        self.original_schedule = [dict(emp_sched) for emp_sched in schedule]
        self.schedule_edited = False
        self.save_schedule_button.setEnabled(True)
        self.export_pdf_button.setEnabled(True)

        week_start = self.week_start_date.date()
        week_dates = self._get_week_dates(week_start)

        headers = ["Name"] + [
            f"{day}\n{week_dates[i].toString('MMM dd')}" for i, day in enumerate(DAYS)
        ]
        self.schedule_result_table.setHorizontalHeaderLabels(headers)

        for row, emp_sched in enumerate(schedule):
            self.schedule_result_table.insertRow(row)

            name_item = QTableWidgetItem(emp_sched["name"])
            name_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            name_item.setFlags(name_item.flags() & ~Qt.ItemFlag.ItemIsEditable)

            emp_role = employees[row].role if row < len(employees) else "N/A"

            if emp_role in ROLE_COLORS:
                r, g, b = ROLE_COLORS[emp_role]
                name_item.setForeground(QColor(r, g, b))

            if emp_role == "Trainee":
                font = name_item.font()
                font.setItalic(True)
                name_item.setFont(font)

            self.schedule_result_table.setItem(row, 0, name_item)

            for col, day in enumerate(DAYS, start=1):
                shift = emp_sched.get(day, "Off")
                shift_combo = ColoredComboBox(SHIFT_COLORS)
                shift_combo.addItems(
                    [
                        "Off",
                        "Off (Designated)",
                        "Lunch",
                        "Lunch (Lead)",
                        "Dinner",
                        "Dinner (Head)",
                        "Dinner (Swing)",
                    ]
                )
                shift_combo.setCurrentText(shift)
                shift_combo.update_color(shift)
                shift_combo.currentTextChanged.connect(self._on_schedule_cell_edited)
                self.schedule_result_table.setCellWidget(row, col, shift_combo)

            if emp_role == "Trainee":
                for col in range(self.schedule_result_table.columnCount()):
                    item = self.schedule_result_table.item(row, col)
                    if item:
                        item.setBackground(QBrush(QColor(250, 250, 250)))

    def _on_schedule_cell_edited(self):
        """Mark schedule as edited when user changes a cell"""
        self.schedule_edited = True
        self.save_schedule_button.setEnabled(True)

    def _get_current_schedule_from_table(self):
        """Extract current schedule from results table"""
        schedule = []
        for row in range(self.schedule_result_table.rowCount()):
            name_item = self.schedule_result_table.item(row, 0)
            emp_schedule = {"name": name_item.text()}

            for col, day in enumerate(DAYS, start=1):
                shift_combo = self.schedule_result_table.cellWidget(row, col)
                emp_schedule[day] = shift_combo.currentText() if shift_combo else "Off"

            schedule.append(emp_schedule)
        return schedule

    def _save_edited_schedule(self):
        """Save current schedule to JSON file"""
        edited_schedule = self._get_current_schedule_from_table()
        timestamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
        filename = f"schedule_{timestamp}.json"

        with open(filename, "w") as f:
            json.dump(edited_schedule, f, indent=4)

        self.schedule_edited = False
        self.save_schedule_button.setEnabled(False)
        msg = f"Schedule saved to {filename}"
        self.schedule_log_label.setText(self.schedule_log_label.text() + f"\n\n[{msg}]")
        print(msg)

    def _load_schedule(self):
        """Load schedule from JSON file"""
        filename, _ = QFileDialog.getOpenFileName(
            self, "Load Schedule", "", "JSON Files (*.json)"
        )

        if filename:
            try:
                with open(filename, "r") as f:
                    schedule = json.load(f)

                self._display_schedule(schedule)
                self.schedule_log_label.setText(
                    f"Loaded schedule from: {os.path.basename(filename)}"
                )
            except Exception as e:
                print(f"Error loading schedule: {e}")
                self.schedule_log_label.setText(f"Error loading schedule: {e}")

    def _export_schedule_pdf(self):
        """Export current schedule to PDF"""
        week_start = self.week_start_date.date()
        week_end = week_start.addDays(6)
        date_range = f"{week_start.toString('MMMM d, yyyy')} - {week_end.toString('MMMM d, yyyy')}"
        default_filename = f"schedule_{week_start.toString('yyyy-MM-dd')}.pdf"

        filename, _ = QFileDialog.getSaveFileName(
            self, "Export Schedule as PDF", default_filename, "PDF Files (*.pdf)"
        )

        if not filename:
            return

        try:
            schedule = self._get_current_schedule_from_table()
            employees = self._collect_employees()

            page_width, page_height = letter[0], letter[1]
            margin_x, margin_y = 0.25 * inch, 0.3 * inch
            available_height = page_height - (margin_y * 2) - 0.7 * inch

            week_dates = self._get_week_dates(week_start)
            headers = ["#", "Name"] + [
                f"{day}\n{week_dates[i].toString('M/d')}" for i, day in enumerate(DAYS)
            ]

            table_data = [headers]
            for idx, emp_sched in enumerate(schedule, start=1):
                row = [str(idx), emp_sched["name"]]
                for day in DAYS:
                    shift = emp_sched.get(day, "Off")
                    row.append(self._format_shift_for_pdf(shift))
                table_data.append(row)

            num_employees = len(schedule)
            estimated_height = (num_employees + 1) * 15
            scale_factor = (
                min(1.0, available_height / estimated_height)
                if estimated_height > available_height
                else 1.0
            )

            header_font_size = max(6, int(10 * scale_factor))
            data_font_size = max(5, int(8 * scale_factor))
            padding = max(1, int(3 * scale_factor))

            table = Table(table_data)

            base_styles = [
                ("BACKGROUND", (0, 0), (-1, 0), colors.grey),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.whitesmoke),
                ("ALIGN", (0, 0), (-1, -1), "CENTER"),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, 0), header_font_size),
                ("FONTNAME", (0, 1), (-1, -1), "Helvetica"),
                ("FONTSIZE", (0, 1), (-1, -1), data_font_size),
                ("FONTNAME", (0, 1), (0, -1), "Helvetica-Bold"),
                ("FONTNAME", (1, 1), (1, -1), "Helvetica-Bold"),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.black),
                ("LEFTPADDING", (0, 0), (-1, -1), padding),
                ("RIGHTPADDING", (0, 0), (-1, -1), padding),
                ("TOPPADDING", (0, 0), (-1, -1), padding - 1),
                ("BOTTOMPADDING", (0, 0), (-1, -1), padding - 1),
            ]

            conditional_styles = self._build_pdf_conditional_styles(schedule, employees)

            table.setStyle(TableStyle(base_styles + conditional_styles))

            doc = SimpleDocTemplate(
                filename,
                pagesize=letter,
                rightMargin=margin_x,
                leftMargin=margin_x,
                topMargin=margin_y,
                bottomMargin=margin_y,
            )

            elements = []
            styles = getSampleStyleSheet()
            title = Paragraph(f"<b>{date_range}</b>", styles["Title"])
            elements.extend([title, Spacer(1, 0.2 * inch), table])

            doc.build(elements)

            self.schedule_log_label.setText(
                self.schedule_log_label.text()
                + f"\n\n[Schedule exported to PDF: {os.path.basename(filename)}]"
            )
            print(f"Schedule exported to PDF: {filename}")

        except Exception as e:
            print(f"Error exporting PDF: {e}")
            import traceback

            traceback.print_exc()
            self.schedule_log_label.setText(f"Error exporting PDF: {e}")

    def _format_shift_for_pdf(self, shift):
        """Convert shift type to PDF display format"""
        shift_formats = {
            "Dinner (Head)": "4:30PM ~ CLOSE",
            "Dinner (Swing)": "3:00PM ~ 10:00PM",
            "Dinner": "4:50PM ~ CLOSE",
            "Lunch (Lead)": "11:00AM ~ 5:00PM",
            "Lunch": "11:00AM ~ 5:00PM",
        }
        return shift_formats.get(shift, "")

    def _build_pdf_conditional_styles(self, schedule, employees):
        """Build conditional styling for PDF table cells"""
        conditional_styles = []

        for row_idx, emp_sched in enumerate(schedule, start=1):
            matching_emp = next(
                (emp for emp in employees if emp.name == emp_sched["name"]), None
            )

            if matching_emp:
                role = matching_emp.role

                if role in ROLE_COLORS:
                    r, g, b = ROLE_COLORS[role]
                    conditional_styles.append(
                        (
                            "BACKGROUND",
                            (1, row_idx),
                            (1, row_idx),
                            colors.Color(r / 255, g / 255, b / 255),
                        )
                    )

                if role == "Trainee":
                    conditional_styles.append(
                        ("FONTNAME", (1, row_idx), (1, row_idx), "Helvetica-Oblique")
                    )
                    for col_idx in range(2, 2 + len(DAYS)):
                        conditional_styles.append(
                            (
                                "BACKGROUND",
                                (col_idx, row_idx),
                                (col_idx, row_idx),
                                colors.Color(0.98, 0.98, 0.98),
                            )
                        )

            for col_idx, day in enumerate(DAYS, start=2):
                shift = emp_sched.get(day, "Off")
                if shift in SHIFT_COLORS and shift in [
                    "Dinner (Head)",
                    "Dinner (Swing)",
                    "Lunch (Lead)",
                    "Off",
                    "Off (Designated)",
                ]:
                    r, g, b = SHIFT_COLORS[shift]
                    conditional_styles.append(
                        (
                            "BACKGROUND",
                            (col_idx, row_idx),
                            (col_idx, row_idx),
                            colors.Color(r / 255, g / 255, b / 255),
                        )
                    )

        return conditional_styles

    def _update_log(self, schedule, penalty_breakdown=None):
        """Update log panel with schedule statistics"""
        employees = self._collect_employees()
        requirements = self._collect_shift_requirements()
        num_employees = len(employees)

        clopening_list = []
        shift_seniority = {}

        for emp_idx, emp_sched in enumerate(schedule):
            emp = employees[emp_idx]

            for i in range(len(DAYS) - 1):
                today_shift = emp_sched.get(DAYS[i], "Off")
                tomorrow_shift = emp_sched.get(DAYS[i + 1], "Off")

                is_closing = today_shift in [
                    "Dinner",
                    "Dinner (Head)",
                    "Dinner (Swing)",
                    "Both",
                ]
                is_opening = tomorrow_shift in ["Lunch", "Lunch (Lead)", "Both"]

                if is_closing and is_opening:
                    clopening_list.append(f"{emp.name} ({DAYS[i]}->{DAYS[i+1]})")

            emp_seniority = num_employees - emp_idx
            for day in DAYS:
                shift_type = emp_sched.get(day, "Off")
                if shift_type in ["Lunch", "Both"]:
                    key = f"{day}_Lunch"
                    shift_seniority.setdefault(key, []).append(emp_seniority)
                if shift_type in ["Dinner", "Both"]:
                    key = f"{day}_Dinner"
                    shift_seniority.setdefault(key, []).append(emp_seniority)

        lines = []
        lines.append("SENIORITY BALANCE:")
        avg_seniority = (num_employees + 1) / 2

        for day in DAYS:
            lunch_key = f"{day}_Lunch"
            dinner_key = f"{day}_Dinner"

            lunch_seniorties = shift_seniority.get(lunch_key, [])
            dinner_seniorties = shift_seniority.get(dinner_key, [])

            lunch_avg = (
                sum(lunch_seniorties) / len(lunch_seniorties) if lunch_seniorties else 0
            )
            dinner_avg = (
                sum(dinner_seniorties) / len(dinner_seniorties)
                if dinner_seniorties
                else 0
            )

            lunch_diff = lunch_avg - avg_seniority
            dinner_diff = dinner_avg - avg_seniority

            lines.append(
                f"  {day}: Lunch {lunch_avg:.1f} ({lunch_diff:+.1f}), Dinner {dinner_avg:.1f} ({dinner_diff:+.1f})"
            )

        lines.append("")

        if clopening_list:
            lines.append(f"CLOPENINGS ({len(clopening_list)}):")
            lines.extend(f"  - {item}" for item in clopening_list)
        else:
            lines.append("No clopenings detected!")

        self.schedule_log_label.setText("\n".join(lines))

    def save_data(self):
        """Save current UI state to file"""
        data = {
            "week_start_date": self.week_start_date.date().toString("yyyy-MM-dd"),
            "full_open_selector_day_states": [
                btn.isChecked() for btn in self.day_buttons
            ],
            "employees": [
                self._get_employee_row_data(r)
                for r in range(self.availability_table.rowCount())
            ],
            "weights": self._get_weights(),
        }

        with open(SAVE_FILE, "w") as f:
            json.dump(data, f, indent=4)

    def load_data(self):
        """Load UI state from file"""
        if not os.path.exists(SAVE_FILE):
            return

        try:
            with open(SAVE_FILE, "r") as f:
                data = json.load(f)
        except (json.JSONDecodeError, Exception) as e:
            print(f"Error loading save file: {e}")
            return

        if "week_start_date" in data:
            date = QDate.fromString(data["week_start_date"], "yyyy-MM-dd")
            if date.isValid():
                self.week_start_date.setDate(date)

        if "full_open_selector_day_states" in data:
            states = data["full_open_selector_day_states"]
            for i, btn in enumerate(self.day_buttons):
                if i < len(states):
                    btn.setChecked(states[i])

        self.availability_table.setRowCount(0)
        for emp_data in data.get("employees", []):
            self._insert_employee_row(self.availability_table.rowCount(), emp_data)

        if "weights" in data:
            weights = data["weights"]
            weight_keys = [
                "lead_lunch_fairness",
                "shift_distribution_base",
                "shift_distribution_seniority",
                "seniority_balance",
                "clopening",
                "gender_balance",
            ]

            for i, key in enumerate(weight_keys):
                if i < len(self.weight_inputs) and key in weights:
                    self.weight_inputs[i].setText(str(weights[key]))

    def closeEvent(self, event):
        """Save data on window close"""
        self.save_data()
        event.accept()


if __name__ == "__main__":
    app = QApplication(sys.argv)
    window = MainWindow()
    window.show()
    sys.exit(app.exec())
