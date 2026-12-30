from __future__ import annotations

import json
import os
import sqlite3
import sys
import time
from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import QDateTime, Qt, QProcess
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDateTimeEdit, QDialog, QFileDialog, QFormLayout, QHBoxLayout,
    QLabel, QLineEdit, QListWidget, QMessageBox, QPlainTextEdit, QPushButton, QSpinBox,
    QTabWidget, QVBoxLayout, QWidget,
)

from . import notebook


def choices(options, value):
    box = QComboBox()
    box.addItems(options)
    box.setCurrentText(value)
    return box


def button(label, action):
    control = QPushButton(label)
    control.setAutoDefault(False)
    control.clicked.connect(action)
    return control


def note_label(text):
    label = QLabel(text)
    label.setWordWrap(True)
    label.setTextFormat(Qt.TextFormat.PlainText)
    return label


class NoteEditor(QDialog):
    def __init__(self, parent, note):
        super().__init__(parent)
        self.note = note
        self.setWindowTitle("编辑记录" if note.uid else "添加记忆或项目")
        self.resize(500, 480)
        form = QFormLayout(self)
        self.kind = choices(notebook.KINDS, note.kind)
        self.title = QLineEdit(note.title)
        self.title.setMaxLength(80)
        self.body = QPlainTextEdit(note.body)
        self.body.setPlaceholderText("写下偏好或约定。项目可分行填写目标、进度、已尝试的方法、待解决的问题和资料来源。")
        self.state = choices(notebook.STATES, note.state)
        form.addRow("分类", self.kind)
        form.addRow("标题", self.title)
        form.addRow("内容", self.body)
        form.addRow("状态", self.state)
        self.times = []
        for name, stamp in (("到时提醒", note.due), ("自动失效", note.expires)):
            enable = QCheckBox(name)
            date = QDateTimeEdit(QDateTime.fromSecsSinceEpoch(stamp) if stamp else
                                 QDateTime.currentDateTime().addSecs(3600))
            date.setDisplayFormat("yyyy-MM-dd HH:mm")
            date.setCalendarPopup(True)
            enable.toggled.connect(date.setEnabled)
            enable.setChecked(bool(stamp))
            date.setEnabled(bool(stamp))
            self.times.append((enable, date))
            form.addRow(enable, date)
        self.watch = QLineEdit(note.watch)
        self.watch.setPlaceholderText("可选，只检查修改时间")
        self.watch.setReadOnly(True)
        line = QHBoxLayout()
        line.addWidget(self.watch)
        line.addWidget(button("选择文件", self.browse))
        line.addWidget(button("清除", self.watch.clear))
        form.addRow("结果文件", line)
        self.kind.currentTextChanged.connect(lambda s: self.watch.setEnabled(s == "项目"))
        form.addRow(note_label("暂停、完成、取消和过期的记录会从后续检索与提醒中移除。仅项目可以监测文件。"))
        form.addRow(button("保存记录", self.store))

    def browse(self):
        name, _ = QFileDialog.getOpenFileName(self, "选择本地结果文件")
        if name:
            self.kind.setCurrentText("项目")
            self.watch.setText(name)

    def store(self):
        due, expires = (dt.dateTime().toSecsSinceEpoch() if check.isChecked() else 0
                        for check, dt in self.times)
        kind = self.kind.currentText()
        watch = self.watch.text() if kind == "项目" else ""
        try:
            stamp = self.note.stamp if watch == self.note.watch else Path(watch).stat().st_mtime_ns if watch else 0
            self.note = notebook.save(replace(self.note, title=self.title.text().strip(), kind=kind,
                body=self.body.toPlainText().strip(), state=self.state.currentText(), due=due, expires=expires,
                watch=watch, stamp=stamp, origin="手动", notified=self.note.notified and self.note.due == due))
        except (ValueError, OSError, sqlite3.Error) as error:
            QMessageBox.warning(self, "无法保存记录", str(error))
            return
        self.accept()


class Preferences(QDialog):
    def __init__(self, controller, parent=None):
        super().__init__(parent)
        self.controller = controller
        self.settings = s = controller.settings
        self.setWindowTitle("桃信 · 记忆与设置")
        self.resize(620, 510)
        self.setStyleSheet("""
            QDialog, QWidget {color:#382f43; background:#fffafd; font: 14px 'Microsoft YaHei UI';}
            QTabBar::tab {padding:9px 13px;} QTabBar::tab:selected {background:#f2dbe7;}
            QLineEdit,QPlainTextEdit,QListWidget,QSpinBox,QComboBox,QDateTimeEdit {
                background:white; border:1px solid #decdd9; border-radius:5px; padding:5px;}
            QListWidget::item {padding:7px;} QListWidget::item:selected {background:#f2dbe7;color:#382f43;}
            QPushButton {background:#f4e5ee; padding:7px 12px; border-radius:6px;}
            QPushButton:hover {background:#ead0e1;} QPushButton#apply {background:#834768;color:white;}
        """)
        layout = QVBoxLayout(self)
        self.tabs = QTabWidget()
        layout.addWidget(self.tabs)
        records = QWidget()
        self.tabs.addTab(records, "记忆与项目")
        column = QVBoxLayout(records)
        self.find = QLineEdit()
        self.find.setPlaceholderText("搜索标题、内容或状态")
        self.find.textChanged.connect(self.refresh)
        column.addWidget(self.find)
        self.list = QListWidget()
        column.addWidget(self.list)
        self.list.itemDoubleClicked.connect(lambda: self.edit())
        self.preview = note_label("")
        self.preview.setMaximumHeight(76)
        self.list.currentRowChanged.connect(self.describe)
        column.addWidget(self.preview)
        actions = QHBoxLayout()
        for title, callback in (("新增", lambda: self.edit(True)), ("编辑", self.edit),
                                ("删除", self.delete), ("同步到文件夹…", self.sync)):
            actions.addWidget(button(title, callback))
        column.addLayout(actions)
        column.addWidget(note_label("记录操作立即生效。桃信中可直接发送「记住 偏好 称呼=老师」或「项目 日鞠：等待中」。"))
        self.fields = {}
        self.refresh()
        privacy = self.tab("记忆范围")
        self.check(privacy, "share_notes", "允许千问和 Codex 使用已保存的记忆与项目")
        self.check(privacy, "codex_history", "允许 Codex 参考其他 Codex 会话")
        self.check(privacy, "dsh_history", "允许 Codex 参考其他 DSH 会话")
        privacy.addRow(note_label("启用后，匹配的文字会发送给对应模型服务。关闭后停止新增引用，已经发送的内容仍可能保留在对话中。"))
        for key, name in (("allow_projects", "允许的标题关键词"), ("exclude_dirs", "排除的目录")):
            box = QPlainTextEdit("\n".join(getattr(s, key)))
            box.setMaximumHeight(70)
            box.setPlaceholderText("每行一个，留空不限" if key == "allow_projects" else "每行一个绝对路径")
            self.fields[key] = box
            privacy.addRow(name, box)
        privacy.addRow(note_label("关键词用于项目名称与外部会话标题。设置排除目录后，无法确定所在目录的外部会话也会跳过。"))
        model = self.tab("模型与提醒")
        self.fields["codex_model"] = QLineEdit(s.codex_model)
        model.addRow("Codex 模型", self.fields["codex_model"])
        for key, label in (("effort", "聊天推理"), ("background_effort", "主动消息推理")):
            self.fields[key] = choices(["low", "medium", "high", "xhigh"], getattr(s, key))
            model.addRow(label, self.fields[key])
        for key, label, lo, hi in (("daily_limit", "每日主动请求上限", 0, 200),
                                   ("leisure_seconds", "生活间隔（秒）", 180, 86400),
                                   ("work_seconds", "工作间隔（秒）", 180, 86400)):
            box = QSpinBox()
            box.setRange(lo, hi)
            box.setValue(getattr(s, key))
            self.fields[key] = box
            model.addRow(label, box)
        self.check(model, "reactions", "根据对话触发桌宠动作")
        self.check(model, "studio_on_start", "启动时加载直播工作台")
        self.pause = choices(["保持当前设置", "恢复提醒", "安静 30 分钟", "安静 2 小时", "安静 8 小时"], "保持当前设置")
        model.addRow("免打扰", self.pause)
        if s.quiet_until > time.time():
            model.addRow("恢复时间", QLabel(time.strftime("%m月%d日 %H:%M", time.localtime(s.quiet_until))))
        dsh = self.tab("千问服务")
        self.install = QProcess(self)
        self.install.finished.connect(self.installed)
        self.install.errorOccurred.connect(self.install_error)
        root = Path(os.environ.get("DSH_HOME") or Path.home() / ".dsh") / "himari-pet"
        file = root / "selection.json"
        route = json.loads(file.read_text("utf-8")) if file.is_file() else {}
        self.provider = QLineEdit(route.get("provider", "himari-qwen"))
        self.model = QLineEdit(route.get("model", "Qwen4-35B-A3B"))
        self.endpoint = QLineEdit()
        self.endpoint.setPlaceholderText("留空时使用 DSH 中该服务的 HTTPS 地址")
        self.reason = choices(["low", "medium", "high", "xhigh"], route.get("reasoningEffort", "xhigh"))
        dsh.addRow("DSH 提供方编号", self.provider)
        dsh.addRow("模型名称", self.model)
        dsh.addRow("核对服务地址", self.endpoint)
        dsh.addRow("推理档位", self.reason)
        dsh.addRow(note_label("请先在 DSH 桌面端配置模型和凭据。登记会更新日鞠专用配置及插件路径，重启对应后台后生效。需要安装 Node.js。"))
        self.register = button("登记当前程序的 DSH 插件与模型", self.register_dsh)
        dsh.addRow(self.register)
        self.registration = note_label("")
        dsh.addRow(self.registration)
        usage = self.tab("今日用量")
        self.usage = note_label("")
        usage.addRow(self.usage)
        usage.addRow(button("刷新统计", self.refresh_stats))
        usage.addRow(note_label("次数按本地日期记录。千问统计发送到 DSH 的请求，Codex 统计命令调用。上限仅约束主动请求，设为 0 可停止。"))
        self.refresh_stats()
        apply = button("保存设置并关闭", self.apply)
        apply.setObjectName("apply")
        layout.addWidget(apply)

    def register_dsh(self):
        root = Path(sys._MEIPASS) if getattr(sys, "frozen", False) else Path(__file__).resolve().parents[2]
        args = [str(root / "scripts/install-dsh.cjs"), "--provider", self.provider.text().strip(),
                "--model", self.model.text().strip(), "--effort", self.reason.currentText()]
        if self.endpoint.text().strip():
            args.extend(["--endpoint", self.endpoint.text().strip()])
        self.setEnabled(False)
        self.registration.setText("正在检查模型并登记插件…")
        self.install.start("node.exe", args)

    def install_error(self, error):
        self.setEnabled(True)
        self.registration.setText("无法运行登记程序。" + self.install.errorString())

    def installed(self, code, status):
        self.setEnabled(True)
        if code == 0 and status == QProcess.ExitStatus.NormalExit:
            self.registration.setText("登记成功。重启日鞠的 DSH 后台后生效。")
        else:
            error = bytes(self.install.readAllStandardError()).decode("utf-8", "replace")
            lines = [s for s in error.splitlines() if s.startswith("Error:")]
            self.registration.setText(lines[0][:200] if lines else "登记失败，请检查 DSH 安装和模型配置。")

    def done(self, code):
        if self.install.state() == QProcess.ProcessState.NotRunning:
            super().done(code)

    def tab(self, name):
        page = QWidget()
        self.tabs.addTab(page, name)
        form = QFormLayout(page)
        form.setVerticalSpacing(10)
        return form

    def check(self, form, field, label):
        control = QCheckBox(label)
        control.setChecked(getattr(self.settings, field))
        form.addRow(control)
        self.fields[field] = control

    def refresh_stats(self):
        lines = []
        for category, count, finished, success, avg in notebook.stats():
            ratio = f"{(success or 0)/finished:.0%}" if finished else "—"
            lines.append(f"{category}　{count} 次请求　已结束 {finished} 次　成功率 {ratio}　平均 {avg or 0:.1f} 秒")
        self.usage.setText("\n\n".join(lines) or "今天还没有请求。")

    def describe(self, i):
        self.preview.setText(self.items[i].body[:110] if i >= 0 else "选择记录查看内容，双击可编辑。")

    def refresh(self):
        self.list.clear()
        self.items = [n for n in notebook.notes() if self.find.text().casefold() in
                      f"{n.title} {n.body} {n.state}".casefold()]
        for n in self.items:
            state = "已过期" if n.expires and n.expires <= time.time() else n.state
            date = time.strftime("%m-%d %H:%M", time.localtime(n.updated / 1e9))
            self.list.addItem(f"{n.kind}　{n.title}　·　{state}　·　{n.origin}　{date}")
        self.list.setCurrentRow(0)
        if not self.items:
            self.preview.setText("暂无匹配的记录。")

    def restart(self):
        if self.controller.pet:
            self.controller.pet.proactive.restart()

    def edit(self, create=False):
        i = self.list.currentRow()
        if i < 0 and not create:
            return
        editor = NoteEditor(self, notebook.Note("偏好", "", "") if create else self.items[i])
        if editor.exec():
            self.refresh()
            self.restart()

    def delete(self):
        i = self.list.currentRow()
        if i >= 0 and QMessageBox.question(self, "删除记录", "删除所选记忆并在下次同步时传递删除操作？",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No) == QMessageBox.StandardButton.Yes:
            notebook.remove(self.items[i].uid)
            self.refresh()
            self.restart()

    def sync(self):
        path = QFileDialog.getExistingDirectory(self, "选择两台设备共用的私人目录", self.settings.sync_folder)
        if not path or QMessageBox.question(self, "合并记忆和设置",
                "将明文同步所有记忆、删除记录、动作偏好与提醒间隔和上限。修改时间较新的条目覆盖旧条目。"
                "排除聊天、授权、文件路径及凭据。同步后将关闭设置页。继续吗？",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
            return
        try:
            notebook.sync(Path(path), self.settings)
        except (ValueError, KeyError, TypeError, OSError, sqlite3.Error) as error:
            QMessageBox.warning(self, "同步失败", str(error))
            return
        self.settings.sync_folder = path
        self.controller.save()
        self.restart()
        self.accept()

    def apply(self):
        values = {}
        for key, control in self.fields.items():
            if isinstance(control, QCheckBox):
                values[key] = control.isChecked()
            elif isinstance(control, QPlainTextEdit):
                values[key] = [s.strip() for s in control.toPlainText().splitlines() if s.strip()]
            elif isinstance(control, QSpinBox):
                values[key] = control.value()
            elif isinstance(control, QComboBox):
                values[key] = control.currentText()
            else:
                values[key] = control.text().strip()
        if self.pause.currentIndex():
            delta = (0, 0, 1800, 7200, 28800)[self.pause.currentIndex()]
            values["quiet_until"] = time.time() + delta if delta else 0
        try:
            replace(self.settings, **values).sanitize()
        except ValueError as error:
            QMessageBox.warning(self, "请检查设置", str(error))
            return
        if any(getattr(self.settings, k) != values[k] for k in notebook.PORTABLE):
            notebook.mark_settings()
        for key, value in values.items():
            setattr(self.settings, key, value)
        self.controller.save()
        self.restart()
        self.accept()
