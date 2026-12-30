from __future__ import annotations

import http.client
import json
import math
import time
from dataclasses import dataclass, replace
from queue import Empty, SimpleQueue
from threading import Event, Thread
from typing import Literal
from uuid import uuid4

from PySide6.QtCore import QEvent, QRect, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QTextOption
from PySide6.QtWidgets import (
    QDialog, QFrame, QHBoxLayout, QLabel, QLineEdit, QPlainTextEdit, QPushButton, QScrollArea,
    QTextEdit, QVBoxLayout, QWidget,
)

from . import himari_codex, notebook
from .config import Settings
from .proactive import quiet_command
from .himari_dsh import DshUnavailable, connect_dsh


QUOTE_START = "日鞠刚才的桌面消息「"
QUOTE_END = "」\n老师发来 "


def message_body(text: str, bubble: str) -> str:
    # 旧版 DSH 只读取 message，也能按桃信引用的方式看到上一句。
    return QUOTE_START + bubble + QUOTE_END + text if bubble else text


def visible_message(text: str) -> str:
    if text.startswith(QUOTE_START) and QUOTE_END in text:
        return text.partition(QUOTE_END)[2]
    return text


@dataclass(frozen=True)
class Draft:
    text: str
    request_id: str
    bubble: str = ""


@dataclass(frozen=True)
class Approval:
    id: str
    tool: str
    detail: str


@dataclass(frozen=True)
class ApprovalDecision:
    id: str
    decision: Literal["allow", "deny"]


@dataclass(frozen=True)
class ChatReply:
    messages: list[dict[str, str]] | None = None
    error: str = ""
    accepted: bool = False
    approval: Approval | None = None
    waiting: bool = False
    delivery_uncertain: bool = False
    emotion: str = ""
    intensity: int = 0


def dsh_payload(action: Draft, settings: Settings) -> dict:
    return {"message": message_body(action.text, action.bubble), "requestId": action.request_id,
            "notes": notebook.recall(action.text, settings)}


def fetch_dsh_reply(output: SimpleQueue[ChatReply], action: Draft | ApprovalDecision | None,
                    settings: Settings) -> None:
    sending = False
    key = None
    start = time.monotonic()
    outcome = "失败"
    try:
        if isinstance(action, Draft):
            payload = dsh_payload(action, settings)
        connection, token = connect_dsh()
        try:
            headers = {"Authorization": f"Bearer {token}"}
            if action is None:
                connection.request("GET", "/history", headers=headers)
            else:
                headers["Content-Type"] = "application/json; charset=utf-8"
                if isinstance(action, Draft):
                    endpoint = "/chat"
                else:
                    endpoint = "/approval"
                    payload = {"id": action.id, "decision": action.decision}
                body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                sending = isinstance(action, Draft)
                if sending:
                    key = notebook.begin_request("千问", None)
                connection.request("POST", endpoint, body, headers)
            response = connection.getresponse()
            reply = json.load(response)
            if not isinstance(reply, dict):
                raise ValueError("invalid DSH response")
            error = reply.get("error", "")
            if not isinstance(error, str):
                raise ValueError("invalid DSH error")
            if response.status != 200:
                output.put(ChatReply(error=error or "DSH 会话暂时不可用",
                                     delivery_uncertain=sending and response.status >= 500))
                return
            messages = reply.get("messages")
            accepted = isinstance(action, Draft) and reply.get("accepted", True) is True
            if not isinstance(messages, list) and (messages is not None or not accepted):
                raise ValueError("invalid DSH messages")
            for item in messages or []:
                if item["role"] == "user":
                    item["text"] = visible_message(item["text"])
            raw_approval = reply.get("approval")
            approval = None
            if raw_approval is not None:
                fields = ("id", "tool", "detail")
                if not isinstance(raw_approval, dict) or any(
                    not isinstance(raw_approval.get(field), str) for field in fields
                ) or not raw_approval["id"] or not raw_approval["tool"]:
                    raise ValueError("invalid DSH approval")
                approval = Approval(**{field: raw_approval[field] for field in fields})
            outcome = "失败" if error else "成功"
            output.put(ChatReply(messages, error, accepted, approval, reply.get("waiting") is True))
        finally:
            connection.close()
    except DshUnavailable as error:
        output.put(ChatReply(error=str(error)))
    except (OSError, http.client.HTTPException, ValueError, KeyError):
        output.put(ChatReply(error="连接不到 DSH，请查看日鞠工作区中的会话状态",
                             delivery_uncertain=sending))
    except Exception as error:
        output.put(ChatReply(error=himari_codex.describe_error(error), delivery_uncertain=sending))
    finally:
        if key is not None:
            notebook.finish_request(key, time.monotonic()-start, outcome)


def fetch_codex_reply(output: SimpleQueue[ChatReply], action: Draft | None, cancel: Event,
                      settings: Settings) -> None:
    try:
        result = None
        if action is not None:
            result = himari_codex.answer(action.text, action.bubble, cancel, settings=settings)
            if cancel.is_set():
                raise InterruptedError
            himari_codex.remember(result, action.text, action.request_id, quote=action.bubble)
        output.put(ChatReply(himari_codex.history(), accepted=action is not None,
                             emotion=result.emotion if result else "", intensity=result.intensity if result else 0))
    except InterruptedError:
        output.put(ChatReply(error="对话已停止，输入框保留了您的消息。"))
    except Exception as error:
        output.put(ChatReply(error=himari_codex.describe_error(error)))


class MessageBubble(QTextEdit):
    def __init__(self, text: str, role: str) -> None:
        super().__init__()
        self.setProperty("role", role)
        self.setReadOnly(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setWordWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        self.document().setDocumentMargin(0)
        self.setPlainText(text)

    def fit(self, limit: int) -> None:
        # 测量和显示共用同一份文档，按气泡实际可用的宽度换行。
        self.ensurePolished()
        margins = self.contentsMargins()
        padding = margins.left() + margins.right()
        doc = self.document()
        doc.setTextWidth(-1)
        width = min(limit, math.ceil(doc.idealWidth()) + padding + 1)
        doc.setTextWidth(max(1, width - padding))
        self.setFixedSize(width, math.ceil(doc.size().height()) + margins.top() + margins.bottom())

    def wheelEvent(self, event) -> None:
        event.ignore()


class HimariChat(QDialog):
    answered = Signal()
    reaction = Signal(str, int)
    changed = Signal()

    def __init__(self, pet: QWidget, model: str = "qwen", settings: Settings | None = None) -> None:
        super().__init__(pet, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint)
        self.setWindowTitle("日鞠 · 桃信")
        self.setModal(False)
        self.setObjectName("himariChat")
        self.model = model
        self.settings = settings
        self._expect_reply = False
        self._cancel = Event()
        self._expanded = False
        self._safe_area = QRect()
        self._messages = []
        self._pending = False
        self._waiting = False
        self._approval: Approval | None = None
        self._active_request: Draft | ApprovalDecision | None = None
        self._draft: Draft | None = None
        self._bubble = ""
        self._bubble_until = 0.0
        self._queued_draft: Draft | None = None
        self._responses: SimpleQueue[ChatReply] = SimpleQueue()
        self._watch = QTimer(self)
        self._watch.setInterval(120)
        self._watch.timeout.connect(self._receive)
        self._refresh = QTimer(self)
        self._refresh.setSingleShot(True)
        self._refresh.setInterval(1500)
        self._refresh.timeout.connect(self._refresh_history)

        self._expand_button = QPushButton("放大")
        self._expand_button.clicked.connect(self._toggle_size)
        close = QPushButton("关闭")
        close.clicked.connect(self.close)
        header = QHBoxLayout()
        title = QLabel("桃信 · Codex" if model == "codex" else "桃信 · 千问")
        title.setObjectName("chatTitle")
        header.addWidget(title, 1)
        header.addWidget(self._expand_button)
        header.addWidget(close)

        self._timeline = QScrollArea()
        self._timeline.setFrameShape(QFrame.Shape.NoFrame)
        self._timeline.setWidgetResizable(True)
        content = QWidget()
        self._rows = QVBoxLayout(content)
        self._rows.setContentsMargins(2, 3, 4, 3)
        self._rows.setSpacing(5)
        self._timeline.setWidget(content)
        self._timeline.viewport().installEventFilter(self)
        bar = self._timeline.verticalScrollBar()
        bar.rangeChanged.connect(lambda low, high: bar.setValue(high))

        self._approval_view = QWidget()
        self._approval_view.hide()
        approval_layout = QVBoxLayout(self._approval_view)
        approval_layout.setContentsMargins(0, 0, 0, 0)
        approval_layout.setSpacing(5)
        approval_layout.addWidget(QLabel("确认这项操作"))
        self._approval_details = QPlainTextEdit()
        self._approval_details.setReadOnly(True)
        self._approval_details.setMinimumHeight(38)
        self._approval_details.setAccessibleName("DSH 操作详情")
        approval_layout.addWidget(self._approval_details, 1)
        self._deny = QPushButton("拒绝")
        self._allow = QPushButton("允许一次")
        self._allow.setObjectName("chatAllow")
        for button in (self._deny, self._allow):
            button.setAutoDefault(False)
        self._deny.clicked.connect(lambda: self._submit_decision("deny"))
        self._allow.clicked.connect(lambda: self._submit_decision("allow"))
        decisions = QHBoxLayout()
        decisions.addStretch()
        decisions.addWidget(self._deny)
        decisions.addWidget(self._allow)
        approval_layout.addLayout(decisions)

        self._status = QLabel()
        self._status.setObjectName("chatStatus")
        self._status.setTextFormat(Qt.TextFormat.PlainText)
        self._status.setWordWrap(True)
        self._status.hide()
        self._input = QLineEdit()
        self._input.setPlaceholderText("给日鞠发消息")
        self._input.setMaxLength(1800)
        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.timeout.connect(self.save_draft)
        if self.settings is not None:
            saved = notebook.draft(self.model)
            if saved:
                self._input.setText(saved[0])
                if saved[1]:
                    self._draft = Draft(*saved)
            self._input.textEdited.connect(lambda: self._save_timer.start(350))
        self._input.returnPressed.connect(self._send)
        self._send_button = QPushButton("发送")
        self._send_button.setObjectName("chatSend")
        self._send_button.clicked.connect(self._send)
        self._composer = QWidget()
        composer = QHBoxLayout(self._composer)
        composer.setContentsMargins(0, 0, 0, 0)
        composer.addWidget(self._input, 1)
        composer.addWidget(self._send_button)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 9, 10, 9)
        layout.setSpacing(7)
        layout.addLayout(header)
        layout.addWidget(self._timeline, 1)
        layout.addWidget(self._approval_view, 1)
        layout.addWidget(self._status)
        layout.addWidget(self._composer)
        self.setStyleSheet("""
            QDialog#himariChat { background: #fff9fc; border: 1px solid #d5afc1; }
            QWidget { font-size: 13px; color: #342a38; }
            QLabel#chatTitle { font-weight: 700; color: #673950; font-size: 15px; }
            QScrollArea, QScrollArea > QWidget > QWidget { background: #fff9fc; }
            QLabel#chatStatus { color: #785568; font-size: 12px; }
            QTextEdit[role="assistant"] { background: #f5e6ef; border-radius: 8px; padding: 6px 9px; }
            QTextEdit[role="user"] { background: #e6edf9; border-radius: 8px; padding: 6px 9px; }
            QLineEdit, QPlainTextEdit { padding: 6px; background: #fff; border: 1px solid #d5afc1; border-radius: 6px; }
            QPushButton { padding: 4px 8px; background: #f2e4eb; border: 0; border-radius: 6px; }
            QPushButton:hover { background: #ead0dd; }
            QPushButton#chatSend, QPushButton#chatAllow { background: #854866; color: #fff; }
            QPushButton#chatSend:disabled, QPushButton#chatAllow:disabled { background: #c6a7b6; }
        """)

    def show_near(self, area: QRect, bubble: str = "") -> None:
        if bubble and not self._input.text().strip():
            self._bubble = bubble
            self._bubble_until = time.monotonic() + 90
        self.place_in(area)
        self.show()
        self.raise_()
        self.activateWindow()
        (self._approval_details if self._approval else self._input).setFocus()
        if not self._pending:
            self._request(None)

    def closeEvent(self, event) -> None:
        self._refresh.stop()
        self.save_draft()
        super().closeEvent(event)

    def save_draft(self):
        if self.settings is None:
            return
        self._save_timer.stop()
        text = self._input.text()
        draft = self._draft if self._draft and self._draft.text == text.strip() else None
        notebook.draft(self.model, (draft.text, draft.request_id, draft.bubble) if draft else (text, "", ""))

    def _local(self, text):
        pause = quiet_command(text)
        if pause is not None:
            self.settings.quiet_until = time.time() + pause if pause else 0
            self.settings.save()
            if pause:
                self.reaction.emit("关心", 2)
                return "免打扰至 " + time.strftime("%m月%d日 %H:%M", time.localtime(self.settings.quiet_until))
            return "已恢复提醒"
        return notebook.command(text, self.model)

    def place_in(self, area: QRect) -> None:
        self._safe_area = area
        bounds = area.adjusted(6, 6, -6, -6)
        preferred_width, preferred_height = (560, 440) if self._expanded else (280, 222)
        width, height = min(preferred_width, bounds.width()), min(preferred_height, bounds.height())
        pet = self.parentWidget().geometry()
        x = pet.left() - width - 8 if pet.center().x() >= bounds.center().x() else pet.right() + 9
        y = pet.center().y() - height // 2
        rect = QRect(min(max(x, bounds.left()), bounds.right() + 1 - width),
                     min(max(y, bounds.top()), bounds.bottom() + 1 - height), width, height)
        if rect != self.geometry():
            self.setGeometry(rect)

    def _toggle_size(self) -> None:
        self._expanded = not self._expanded
        self._expand_button.setText("缩小" if self._expanded else "放大")
        self.place_in(self._safe_area)

    def _send(self) -> None:
        message = self._input.text().strip()
        if self._waiting or self._input.isReadOnly() or not message:
            return
        if self.settings is not None:
            try:
                response = self._local(message)
            except ValueError as error:
                self._status.setText(str(error))
                self._status.show()
                return
            if response:
                self._input.clear()
                self._draft = None
                self.save_draft()
                self._status.setText(response)
                self._status.show()
                self.changed.emit()
                return
        if self._draft is None or self._draft.text != message:
            context = self._bubble if time.monotonic() < self._bubble_until else ""
            self._draft = Draft(message, str(uuid4()), context)
        self.save_draft()
        self._input.setReadOnly(True)
        self._show_messages([*self._messages, {"role": "user", "text": message}])
        if self._pending:
            self._queued_draft = self._draft
            self._send_button.setEnabled(False)
            self._status.setText("读取对话后会发送…")
            return
        self._request(self._draft)

    def _submit_decision(self, decision: Literal["allow", "deny"]) -> None:
        if not self._pending and self._approval is not None:
            self._request(ApprovalDecision(self._approval.id, decision))

    def _refresh_history(self) -> None:
        if self.isVisible() and self._waiting and self._approval is None and not self._pending:
            self._request(None)

    def _update_approval(self, approval: Approval | None) -> None:
        if approval == self._approval:
            return
        self._approval = approval
        if approval is not None:
            self._approval_details.setPlainText(f"{approval.tool}\n\n{approval.detail}")
        self._approval_view.setVisible(approval is not None)
        self._timeline.setVisible(approval is None)
        self._composer.setVisible(approval is None)

    def _request(self, action: Draft | ApprovalDecision | None) -> None:
        self._refresh.stop()
        self._pending = True
        self._active_request = action
        self._send_button.setEnabled(action is None and not self._waiting)
        self._allow.setEnabled(False)
        self._deny.setEnabled(False)
        status = {
            Draft: "等日鞠回复…",
            ApprovalDecision: "正在提交选择…",
        }.get(type(action))
        if status is None and not self._waiting:
            status = "正在读取桃信…"
        if status is not None:
            self._status.setText(status)
            self._status.show()
        if isinstance(action, Draft):
            self._expect_reply = True
            self.reaction.emit("思考", 1)
        settings = replace(self.settings) if self.settings else Settings()
        if self.model == "codex":
            self._cancel = Event()
            Thread(target=fetch_codex_reply, args=(self._responses, action, self._cancel, settings), daemon=True).start()
        else:
            Thread(target=fetch_dsh_reply, args=(self._responses, action, settings), daemon=True).start()
        self._watch.start()

    def deactivate(self) -> None:
        self._cancel.set()
        self._queued_draft = None
        self.close()

    def busy(self) -> bool:
        return self._pending or self._waiting or (self.isVisible() and bool(self._input.text().strip()))

    def refresh_announcement(self) -> None:
        if self.isVisible() and not self._pending:
            self._request(None)

    def _receive(self) -> None:
        try:
            reply = self._responses.get_nowait()
        except Empty:
            return
        self._watch.stop()
        self._pending = False
        action, self._active_request = self._active_request, None
        queued, self._queued_draft = self._queued_draft, None
        redraw = isinstance(action, Draft) or queued is not None
        if reply.messages is not None:
            redraw |= self._messages != reply.messages
            self._messages = reply.messages
        draft = self._draft
        if draft is not None:
            recorded = reply.messages is not None and any(
                message.get("role") == "user" and message.get("requestId") == draft.request_id
                for message in reply.messages
            )
            if recorded or (reply.accepted and action == draft):
                self.answered.emit()
                if self._bubble == draft.bubble:
                    self._bubble = ""
                if reply.messages is None:
                    self._messages.append({"role": "user", "text": draft.text, "requestId": draft.request_id})
                    redraw = True
                self._draft = None
                if self._input.text().strip() == draft.text:
                    self._input.clear()
                self.save_draft()
        if reply.messages is not None or reply.accepted:
            self._waiting = reply.waiting or reply.approval is not None
            self._update_approval(reply.approval)
            if queued is not None and queued is self._draft and not self._waiting and reply.messages is not None:
                self._show_messages([*self._messages, {"role": "user", "text": queued.text}])
                self._request(queued)
                return
        elif isinstance(action, ApprovalDecision):
            self._waiting = True
            self._update_approval(None)
        self._input.setReadOnly(False)
        self._send_button.setEnabled(not self._waiting)
        self._allow.setEnabled(self._approval is not None)
        self._deny.setEnabled(self._approval is not None)
        status = reply.error
        if self._waiting and self._approval is None and not status:
            status = "等日鞠继续处理…"
        elif action is None and self._draft is not None and not status:
            status = "消息还在输入框里，可以重新发送。"
        self._status.setText(status)
        self._status.setVisible(bool(status))
        if redraw:
            self._show_messages(self._messages)
        if self._expect_reply and not self._waiting and not reply.delivery_uncertain:
            self._expect_reply = False
            if not reply.error and self.isVisible() and self._messages and self._messages[-1]["role"] == "assistant":
                if reply.emotion:
                    self.reaction.emit(reply.emotion, reply.intensity)
                else:
                    self.reaction.emit(self._messages[-1]["text"], -1)
        if self.isVisible() and reply.delivery_uncertain:
            self._request(None)
            self._input.setReadOnly(True)
            self._send_button.setEnabled(False)
            self._status.setText("正在核对消息是否送达…")
        elif self.isVisible() and self._waiting and self._approval is None:
            self._refresh.start()

    def eventFilter(self, watched, event):
        if (event.type() == QEvent.Type.Resize and watched is self._timeline.viewport()
                and event.size().width() != event.oldSize().width()):
            self._fit_messages()
        return super().eventFilter(watched, event)

    def _fit_messages(self) -> None:
        margins = self._rows.contentsMargins()
        width = self._timeline.viewport().width() - margins.left() - margins.right()
        if width <= 0:
            return
        for i in range(self._rows.count()):
            widget = self._rows.itemAt(i).widget()
            if isinstance(widget, MessageBubble):
                widget.fit(int(width * .88))
            elif isinstance(widget, QPushButton):
                widget.setMaximumWidth(width)

    def _show_messages(self, messages) -> None:
        while self._rows.count():
            item = self._rows.takeAt(0)
            if item.widget() is not None:
                item.widget().deleteLater()
        for message in messages:
            is_user = message["role"] == "user"
            text = message["text"]
            if self.model == "codex":
                text = himari_codex.notice_text(text, message.get("channel"))
            bubble = MessageBubble(text, "user" if is_user else "assistant")
            self._rows.addWidget(bubble, alignment=Qt.AlignmentFlag.AlignRight if is_user else Qt.AlignmentFlag.AlignLeft)
            if self.model == "codex" and not is_user and message.get("source"):
                url = QUrl(message["source"], QUrl.ParsingMode.StrictMode)
                if url.isValid() and url.scheme() == "https" and url.host() and not url.userInfo():
                    link = QPushButton("查看来源 · " + url.host().removeprefix("www."))
                    link.setAutoDefault(False)
                    link.setToolTip(url.toString())
                    link.clicked.connect(lambda checked, target=url: QDesktopServices.openUrl(target))
                    self._rows.addWidget(link, alignment=Qt.AlignmentFlag.AlignLeft)
        self._rows.addStretch(1)
        self._fit_messages()
        bar = self._timeline.verticalScrollBar()
        QTimer.singleShot(0, self, lambda: bar.setValue(bar.maximum()))
