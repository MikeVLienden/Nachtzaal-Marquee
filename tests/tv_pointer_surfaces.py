"""Marquee's cursor applies to newly created/focused surfaces but not the desktop."""

import os

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QCursor, QGuiApplication, QMouseEvent, QWindow
from PySide6.QtTest import QTest
from app.pointer import TVPointer

app = QGuiApplication([])
main = QWindow()
main.resize(500, 350)
main.setCursor(QCursor(Qt.CrossCursor))
cursor = TVPointer(app, 120)
main.show()
QTest.qWait(20)
assert cursor.hidden and main.cursor().shape() == Qt.BlankCursor

late = QWindow()
late.resize(260, 145)
late.setCursor(QCursor(Qt.PointingHandCursor))
late.show()
QTest.qWait(20)
assert late.cursor().shape() == Qt.BlankCursor

# Window activation renews a blank cursor after the platform/theme reset it.
late.unsetCursor()
app.sendEvent(late, QEvent(QEvent.WindowActivate))
QTest.qWait(20)
assert late.cursor().shape() == Qt.BlankCursor

p = QPointF(120, 72)
event = QMouseEvent(
    QEvent.MouseButtonPress, p, late.mapToGlobal(p.toPoint()), Qt.LeftButton, Qt.LeftButton, Qt.NoModifier
)
app.sendEvent(late, event)
assert not cursor.hidden and main.cursor().shape() == Qt.CrossCursor
assert late.cursor().shape() == Qt.PointingHandCursor
QTest.qWait(150)
assert cursor.hidden and late.cursor().shape() == Qt.BlankCursor

late.close()
late.deleteLater()
QTest.qWait(5)
cursor.close()
assert main.cursor().shape() == Qt.CrossCursor and QGuiApplication.overrideCursor() is None
main.close()
print('Cursor is scoped to Marquee surfaces, including late activation; original cursor restored.')
