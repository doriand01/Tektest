import sys
from dataclasses import dataclass
from typing import List, Optional, Tuple
import json

from PySide6.QtCore import Qt, QObject, Signal, Slot, QThread
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QLineEdit, QPushButton, QLabel,
    QVBoxLayout, QHBoxLayout, QGroupBox, QListWidget, QListWidgetItem,
    QMessageBox, QFormLayout, QSplitter, QStatusBar, QTextEdit, QDialog
)

from servbud.wrapper.web import (
    navigate_to_dashboard,
    driver, short_wait, EC, By,
)

from servbud.engine.rules import VehicleStatusAsOfRO as VStat
from servbud.engine.core import PHRASE_TO_TAGS
from servbud.util import generate_chatgpt_report, render_markdown, dismiss_by_clicking_center

from selenium.common.exceptions import TimeoutException, StaleElementReferenceException
from selenium.webdriver.common.keys import Keys
from selenium import webdriver

from fpdf import FPDF


# ---------------------------
# Data model for displaying ROs
# ---------------------------
@dataclass
class ROItem:
    ro_id: str
    display_text: str  # e.g. "[Customer]'s [Vehicle]"

# ---------------------------
# Selenium helper functions
# ---------------------------
def fetch_open_ros() -> List[ROItem]:
    """Return all open RO elements' IDs and visible text."""
    elems = short_wait.until(
        EC.presence_of_all_elements_located((By.CSS_SELECTOR, "[data-repair-order-id]"))
    )

    items: List[ROItem] = []
    for el in elems:
        ro_id = el.get_attribute("data-repair-order-id") or ""
        text = (el.text or "").strip()
        # If Tekmetric splits text, el.text usually still contains it.
        if ro_id:
            items.append(ROItem(ro_id=ro_id, display_text=text))
    return items


def click_ro_by_id(ro_id: str) -> Tuple[bytes, VStat]:
    """
    Click a specific RO by data-repair-order-id.
    Returns screenshot bytes of the RO header after navigation (more stable than row screenshot).
    """

    # If we're not on a page/view that contains RO links anymore, try going back.
    # (Tekmetric often navigates into the RO detail view.)
    try:
        short_wait.until(EC.presence_of_element_located((By.CSS_SELECTOR, "[data-repair-order-id]")))
    except TimeoutException:
        driver.back()

    # Re-wait for the list to be present after going back (or if it was already there)
    short_wait.until(EC.presence_of_element_located((By.CSS_SELECTOR, "[data-repair-order-id]")))

    # Now click the target RO
    selector = f"[data-repair-order-id='{ro_id}']"

    # Retry a couple times to handle re-renders / stale elements
    last_exc = None
    for _ in range(3):
        try:
            target = short_wait.until(EC.presence_of_element_located((By.CSS_SELECTOR, selector)))
            driver.execute_script("arguments[0].scrollIntoView({block:'center'});", target)

            try:
                short_wait.until(EC.element_to_be_clickable((By.CSS_SELECTOR, selector))).click()
            except Exception:
                driver.execute_script("arguments[0].click();", target)

            header = short_wait.until(EC.presence_of_element_located((By.XPATH, "//h2")))
            preview_png = header.screenshot_as_png

            carfax_button = short_wait.until(EC.element_to_be_clickable(
                (By.XPATH,
                 "//*[contains(@class, 'pendo-ro-carfax')]"
                 "/following-sibling::*[normalize-space(.)='View']"
                 )))
            carfax_button.click()

            dialog_body = short_wait.until(
                EC.presence_of_element_located((By.CSS_SELECTOR, "[data-testid='dialog-content']"))
            )

            rows = short_wait.until(lambda d: dialog_body.find_elements(
                By.XPATH,
                ".//table[.//th[normalize-space()='Odometer'] and .//th[normalize-space()='Description']]//tbody//tr[td]"
            ))

            # ✅ Build history in the format VStat expects:
            # { "YYYY/MM/DD - 12345mi": ["oil_change", "tire_rotation", ...], ... }
            history: dict[str, list[str]] = {}

            for row in rows:
                text = row.text
                lines = text.split("\n")
                if not lines:
                    continue

                # First line format assumption: "<date> <mileage>"
                # Adjust this if Tekmetric/Carfax uses a different separator.
                first = lines.pop(0).strip()

                try:
                    date_str, mileage_str = first.split(" ", 1)
                except ValueError:
                    # If the first line isn't in expected format, skip or log it
                    continue

                mileage_str = mileage_str.strip()
                if mileage_str == "-":
                    mileage_key = "???"
                else:
                    mileage_key = mileage_str.replace(",", "")

                date_mileage_key = f"{date_str} - {mileage_key}mi"

                tag_values: set[str] = set()

                for svc_line in lines:
                    svc_line = svc_line.strip()
                    if not svc_line:
                        continue

                    # Find first matching tag for this service line
                    matched = False
                    for pattern, tags in PHRASE_TO_TAGS:
                        if pattern.search(svc_line):
                            # tags is a tuple like (ServiceTag.OIL_CHANGE,)
                            # store the enum "value" (what ServiceTag(...) expects)
                            for t in tags:
                                tag_values.add(t.value if hasattr(t, "value") else str(t))
                            matched = True
                            break  # stop at first match per line (optional)
                    # if you want multiple tags per line, remove the break and matched flag

                history[date_mileage_key] = sorted(tag_values)

            selected_ro_status = VStat(history)
            return preview_png, selected_ro_status

        except (StaleElementReferenceException, TimeoutException) as e:
            last_exc = e

    # If we got here, all retries failed
    raise last_exc


def refresh_page() -> None:
    driver.refresh()


# ---------------------------
# Worker running in QThread
# ---------------------------


class AIWorker(QObject):
    finished = Signal(str)   # report text
    error = Signal(str)

    @Slot(object)
    def generate_report(self, status):
        try:
            resp = json.loads(generate_chatgpt_report(status).text)
            text = resp['output'][0]['content'][0]['text']
            self.finished.emit(text)
        except Exception as e:
            self.error.emit(f"{e!r}")

    @Slot(object)
    def send_message(self, message: str):
        pass


class SeleniumWorker(QObject):
    ros_loaded = Signal(list)            # List[ROItem]
    ro_selected = Signal(bytes, str, str, VStat)  # png, status_text, ro_id
    error = Signal(str)
    status = Signal(str)

    @Slot()
    def load_ros(self):
        try:
            self.status.emit("Loading open repair orders…")
            items = fetch_open_ros()
            self.ros_loaded.emit(items)
            self.status.emit(f"Loaded {len(items)} open ROs.")
        except Exception as e:
            self.error.emit(f"Failed to load ROs: {e!r}")

    @Slot(str)
    def select_ro(self, ro_id: str):
        try:
            self.status.emit(f"Selecting RO {ro_id}…")
            png, status = click_ro_by_id(ro_id)
            self.ro_selected.emit(png, f"Selected RO {ro_id}.", ro_id, status)
        except Exception as e:
            self.error.emit(f"Failed to select RO: {e!r}")

    @Slot()
    def refresh_and_reload(self):
        try:
            self.status.emit("Refreshing page…")
            refresh_page()
            self.status.emit("Reloading open ROs…")
            items = fetch_open_ros()
            self.ros_loaded.emit(items)
            self.status.emit(f"Refreshed. Loaded {len(items)} open ROs.")
        except Exception as e:
            self.error.emit(f"Failed to refresh/reload: {e!r}")


# ---------------------------
# Main UI
# ---------------------------
class MainUserInterface(QMainWindow):
    # UI -> worker requests (queued into worker thread)
    request_load_ros = Signal()
    request_refresh_and_reload = Signal()
    request_select_ro = Signal(str)
    request_generate_report = Signal(object)

    def __init__(self):
        super().__init__()
        self.selected_ro_status = None
        self.setWindowTitle("ServBud")
        self.resize(1100, 700)

        # --- worker thread setup (this is the ONLY thread that touches Selenium) ---
        self.thread = QThread(self)
        self.worker = SeleniumWorker()
        self.worker.moveToThread(self.thread)

        # --- AI worker thread setup ---
        self.ai_thread = QThread(self)
        self.ai_worker = AIWorker()
        self.ai_worker.moveToThread(self.ai_thread)
        self.ai_thread.start()

        # UI -> AI worker
        self.request_generate_report.connect(self.ai_worker.generate_report)
        self.ai_worker.finished.connect(self.on_report_ready)
        self.ai_worker.error.connect(self.on_report_error)

        # UI -> Worker
        self.request_load_ros.connect(self.worker.load_ros)
        self.request_refresh_and_reload.connect(self.worker.refresh_and_reload)
        self.request_select_ro.connect(self.worker.select_ro)

        # Worker -> UI
        self.worker.ros_loaded.connect(self.on_ros_loaded)
        self.worker.ro_selected.connect(self.on_ro_selected)
        self.worker.error.connect(self.on_error)
        self.worker.status.connect(self.on_status)

        self.thread.start()

        # --- widgets ---
        self.search_bar = QLineEdit()
        self.search_bar.setPlaceholderText("Search open ROs (customer, vehicle, RO #, etc.)…")
        self.search_button = QPushButton("Search & Select")
        self.refresh_button = QPushButton("Refresh")
        self.reload_button = QPushButton("Reload List")

        self.results_list = QListWidget()
        self.results_list.setSelectionMode(QListWidget.SingleSelection)

        self.screenshot_label = QLabel("RO preview will appear here.")
        self.screenshot_label.setAlignment(Qt.AlignCenter)
        self.screenshot_label.setMinimumHeight(300)
        self.screenshot_label.setStyleSheet(
            "QLabel { border: 1px solid #bbb; border-radius: 8px; padding: 8px; }"
        )
        # Track which RO is currently selected (for report button)
        self.selected_ro_id: str | None = None

        # --- AI assistant widgets ---
        self.ai_output = QTextEdit()
        self.ai_output.setReadOnly(True)
        self.ai_output.setPlaceholderText("AI agent output will appear here…")

        self.ai_chat_input = QTextEdit()
        self.ai_chat_input.setPlaceholderText("Type a message to the AI agent…")
        self.ai_chat_input.setFixedHeight(90)

        self.ai_send_button = QPushButton("Send")
        self.generate_report_button = QPushButton("Generate Report")
        self.export_report_button = QPushButton("Export Report as PDF")
        self.clear_button = QPushButton("Clear Chat")
        self.generate_report_button.setEnabled(False)  # enabled once an RO is selected
        self.export_report_button.setEnabled(False)  # enabled once a report is generated
        self.clear_button.setEnabled(False)


        # Keep a copy of current RO items (for search mapping)
        self.current_ros: List[ROItem] = []

        # --- layout left pane ---
        left_group = QGroupBox("Open Repair Orders")
        left_layout = QVBoxLayout(left_group)

        controls = QHBoxLayout()
        controls.addWidget(self.search_bar, 1)
        controls.addWidget(self.search_button)
        controls.addWidget(self.refresh_button)
        controls.addWidget(self.reload_button)

        left_layout.addLayout(controls)
        left_layout.addWidget(self.results_list, 1)

        # --- layout right pane ---
        # --- layout right pane (split top/bottom) ---
        right_group = QGroupBox("RO Detail")
        right_layout = QVBoxLayout(right_group)

        # Top half: visual confirmation
        preview_group = QGroupBox("Visual Confirmation")
        preview_layout = QVBoxLayout(preview_group)
        preview_layout.addWidget(self.screenshot_label, 1)

        # Bottom half: AI assistant
        ai_group = QGroupBox("AI Assistant")
        ai_layout = QVBoxLayout(ai_group)

        ai_layout.addWidget(self.ai_output, 1)

        chat_row = QHBoxLayout()
        chat_row.addWidget(self.ai_chat_input, 1)

        button_col = QVBoxLayout()
        button_col.addWidget(self.ai_send_button)
        button_col.addWidget(self.generate_report_button)
        button_col.addWidget(self.export_report_button)
        button_col.addWidget(self.clear_button)
        button_col.addStretch(1)

        chat_row.addLayout(button_col)
        ai_layout.addLayout(chat_row)

        # Split preview vs AI assistant vertically
        right_splitter = QSplitter(Qt.Vertical)
        right_splitter.addWidget(preview_group)
        right_splitter.addWidget(ai_group)
        right_splitter.setStretchFactor(0, 3)
        right_splitter.setStretchFactor(1, 2)

        right_layout.addWidget(right_splitter, 1)


        splitter = QSplitter(Qt.Horizontal)
        splitter.addWidget(left_group)
        splitter.addWidget(right_group)
        splitter.setStretchFactor(0, 2)
        splitter.setStretchFactor(1, 3)

        root = QWidget()
        root_layout = QVBoxLayout(root)
        root_layout.addWidget(splitter)

        self.setCentralWidget(root)

        # Status bar
        self.setStatusBar(QStatusBar())
        self.on_status("Ready.")

        # --- signals ---
        self.search_button.clicked.connect(self.search_and_select)
        self.refresh_button.clicked.connect(self.refresh_page)
        self.reload_button.clicked.connect(self.reload_list)
        self.results_list.itemDoubleClicked.connect(self.select_from_list)
        self.ai_send_button.clicked.connect(self.send_ai_message)
        self.generate_report_button.clicked.connect(self.generate_report_for_selected_ro)
        self.export_report_button.clicked.connect(self.export_report_for_ro)
        self.clear_button.clicked.connect(self.clear_chat)


        # Initial load
        self.reload_list()

    def clear_chat(self):
        self.ai_output.clear()
        self.clear_button.setEnabled(False)

    def closeEvent(self, event):
        # Clean thread shutdown
        self.thread.quit()
        self.thread.wait(1500)

        self.ai_thread.quit()
        self.ai_thread.wait(1500)
        super().closeEvent(event)

    # -------------------
    # UI actions
    # -------------------
    @Slot()
    def reload_list(self):
        # queue into worker thread
        self.request_load_ros.emit()

    @Slot()
    def refresh_page(self):
        # queue into worker thread
        self.request_refresh_and_reload.emit()

    @Slot()
    def search_and_select(self):
        query = self.search_bar.text().strip().lower()
        if not query:
            self.on_status("Type something to search.")
            return

        # Filter current list locally (fast)
        matches = [
            ro for ro in self.current_ros
            if query in (ro.display_text or "").lower() or query in (ro.ro_id or "").lower()
        ]

        self.results_list.clear()

        for ro in matches:
            item = QListWidgetItem(f"{ro.display_text}  (id: {ro.ro_id})")
            item.setData(Qt.UserRole, ro.ro_id)
            self.results_list.addItem(item)

        if not matches:
            self.on_status("No matches.")
            return

        # Auto-select first match and click it
        first = self.results_list.item(0)
        self.results_list.setCurrentItem(first)
        ro_id = first.data(Qt.UserRole)

        # queue into worker thread
        self.request_select_ro.emit(ro_id)

    @Slot(QListWidgetItem)
    def select_from_list(self, item: QListWidgetItem):
        ro_id = item.data(Qt.UserRole)
        # queue into worker thread
        self.request_select_ro.emit(ro_id)

    # -------------------
    # Worker callbacks
    # -------------------
    @Slot(list)
    def on_ros_loaded(self, items: list):
        # items are ROItem objects
        self.current_ros = items
        self.results_list.clear()

        for ro in self.current_ros:
            text = ro.display_text if ro.display_text else f"(RO id: {ro.ro_id})"
            item = QListWidgetItem(text)
            item.setData(Qt.UserRole, ro.ro_id)
            self.results_list.addItem(item)

    @Slot(bytes, str, str, object)
    def on_ro_selected(self, png: bytes, status_text: str, ro_id: str, status: VStat):
        self.selected_ro_id = ro_id
        self.selected_ro_status = status
        self.generate_report_button.setEnabled(True)
        pixmap = QPixmap()
        pixmap.loadFromData(png)
        if not pixmap.isNull():
            self.screenshot_label.setPixmap(
                pixmap.scaled(
                    self.screenshot_label.size(),
                    Qt.KeepAspectRatio,
                    Qt.SmoothTransformation
                )
            )
        self.on_status(status_text)

    @Slot(str)
    def on_error(self, msg: str):
        self.on_status("Error.")
        QMessageBox.critical(self, "ServBud Error", msg)

    @Slot(str)
    def on_status(self, msg: str):
        self.statusBar().showMessage(msg)

    @Slot()
    def send_ai_message(self):
        dialog = QDialog(self)
        layout = QVBoxLayout(dialog)
        layout.addWidget(QLabel("AI messaging not yet implemented!"))
        dialog.exec()
        """
        msg = self.ai_chat_input.toPlainText().strip()
        if not msg:
            return

        # Render user's message in output area (placeholder behavior)
        self.ai_output.append(f"<b>You:</b> {msg}")
        self.ai_chat_input.clear()

        # TODO: send msg + selected_ro_id context to your AI agent
        # For now:
        self.ai_output.append("<i>Agent:</i> (hook me up to your agent here)\n")
        """
    @Slot(str)
    def on_report_ready(self, report_text: str):
        self.ai_output.append(f"<pre>{report_text}</pre>\n")
        self.generate_report_button.setEnabled(True)
        self.export_report_button.setEnabled(True)
        self.clear_button.setEnabled(True)

    @Slot(str)
    def on_report_error(self, err: str):
        self.ai_output.append(f"<b>Error:</b> {err}\n")
        self.generate_report_button.setEnabled(True)

    @Slot()
    def generate_report_for_selected_ro(self):
        if not self.selected_ro_status:
            QMessageBox.information(self, "No RO selected", "Select an RO first.")
            return

        self.generate_report_button.setEnabled(False)
        self.ai_output.append(f"<b>System:</b> Generating report for RO {self.selected_ro_id}…")

        # queue to AI thread
        self.request_generate_report.emit(self.selected_ro_status)

    @Slot()
    def export_report_for_ro(self):
        output = self.ai_output.toPlainText().strip()
        pdf = FPDF()
        pdf.add_page()
        pdf.set_auto_page_break(auto=True, margin=15)
        pdf.add_font(
            "DejaVu",
            "",
            r"C:\Windows\Fonts\DejaVuSans.ttf",
            uni=True
        )
        pdf.add_font(
            "DejaVu",
            "B",
            r"C:\Windows\Fonts\DejaVuSans-Bold.ttf",
            uni=True
        )

        pdf.add_font(
            "DejaVu",
            "I",
            r"C:\Windows\Fonts\DejaVuSans-Oblique.ttf",
            uni=True
        )
        pdf.set_font("DejaVu", size=10)
        render_markdown(pdf, output)
        filename = f"Report_for_{self.selected_ro_id}.pdf"
        pdf.output(filename)


# ---------------------------
# Login Window
# ---------------------------
class LoginWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("ServBud Login")
        self.resize(420, 220)

        root = QWidget()
        layout = QVBoxLayout(root)

        form = QFormLayout()
        self.username = QLineEdit()
        self.username.setPlaceholderText("Email / username")

        self.password = QLineEdit()
        self.password.setPlaceholderText("Password")
        self.password.setEchoMode(QLineEdit.Password)  # ✅ hide password

        form.addRow("Username", self.username)
        form.addRow("Password", self.password)

        self.login_btn = QPushButton("Login")
        self.login_btn.clicked.connect(self.handle_login)

        layout.addLayout(form)
        layout.addWidget(self.login_btn)
        layout.addStretch(1)

        self.setCentralWidget(root)

    def handle_login(self):
        uname = self.username.text().strip()
        pwd = self.password.text()

        if not uname or not pwd:
            QMessageBox.warning(self, "Missing info", "Enter username and password.")
            return

        try:
            navigate_to_dashboard(uname, pwd)
            dismiss_by_clicking_center(driver, short_wait)

        except Exception as e:
            QMessageBox.critical(self, "Login failed", f"{e!r}")
            return

        self.main_ui = MainUserInterface()
        self.main_ui.show()
        self.close()


def main():
    app = QApplication(sys.argv)
    window = LoginWindow()
    window.show()
    sys.exit(app.exec())

if __name__ == "__main__":
    main()
