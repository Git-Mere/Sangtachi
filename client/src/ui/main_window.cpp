#include "sangtachi/ui/main_window.hpp"

#include "sangtachi/control/constants.hpp"
#include "sangtachi/platform/session_end.hpp"
#include "sangtachi/platform/wait.hpp"

#include <QApplication>
#include <QCheckBox>
#include <QClipboard>
#include <QCloseEvent>
#include <QGridLayout>
#include <QHBoxLayout>
#include <QHeaderView>
#include <QLabel>
#include <QLineEdit>
#include <QMessageBox>
#include <QPushButton>
#include <QTableWidget>
#include <QVBoxLayout>

#include <string_view>

namespace sangtachi::ui {

namespace {

QString to_qt(std::string_view text) {
    return QString::fromUtf8(text.data(), static_cast<qsizetype>(text.size()));
}

}  // namespace

MainWindow::MainWindow(GuiUi& ui) : ui_(ui) {
    setWindowTitle("Sangtachi");

    name_ = new QLineEdit(this);
    host_ = new QPushButton("Host", this);
    room_input_ = new QLineEdit(this);
    room_input_->setPlaceholderText("Room code");
    join_ = new QPushButton("Join", this);
    leave_ = new QPushButton("Leave", this);
    room_ = new QLabel(this);
    room_->setTextInteractionFlags(Qt::TextSelectableByMouse);
    // 방 코드 자리를 처음부터 잡는다. 안 잡으면 방에 들어가 코드가 보일 때 창이 넓어진다.
    room_->setMinimumWidth(room_->fontMetrics().horizontalAdvance("Room: WWWWWW"));
    copy_ = new QPushButton("Copy", this);
    virtual_ip_ = new QLabel(this);
    lock_ = new QCheckBox("Lock room", this);
    member_count_ = new QLabel(this);
    members_ = new QTableWidget(0, 3, this);
    members_->setHorizontalHeaderLabels({"Name", "Virtual IP", "Status"});
    members_->verticalHeader()->hide();
    members_->verticalHeader()->setDefaultSectionSize(34);
    members_->horizontalHeader()->setSectionResizeMode(QHeaderView::Stretch);
    members_->setEditTriggers(QAbstractItemView::NoEditTriggers);
    members_->setSelectionMode(QAbstractItemView::NoSelection);
    // 참가 요청 줄의 두 버튼만 꾸민다. 표의 칸을 채우지 않고 둥근 모서리와 여백으로 버튼으로 보이게 한다 (ADR 0048).
    members_->setStyleSheet(
        "QPushButton#accept, QPushButton#reject { border-radius: 6px; padding: 3px 12px; font-weight: 600; }"
        "QPushButton#accept { background: #2e7d32; color: white; border: 1px solid #1b5e20; }"
        "QPushButton#accept:hover { background: #388e3c; }"
        "QPushButton#accept:pressed { background: #1b5e20; }"
        "QPushButton#reject { background: white; color: #c62828; border: 1px solid #c62828; }"
        "QPushButton#reject:hover { background: #ffebee; }"
        "QPushButton#reject:pressed { background: #ffcdd2; }");
    status_ = new QLabel(this);
    status_->setWordWrap(true);

    auto* grid = new QGridLayout;
    grid->addWidget(new QLabel("Name", this), 0, 0);
    grid->addWidget(name_, 0, 1);
    grid->addWidget(host_, 0, 2);
    grid->addWidget(new QLabel("Join room", this), 1, 0);
    grid->addWidget(room_input_, 1, 1);
    grid->addWidget(join_, 1, 2);
    auto* room_row = new QHBoxLayout;
    room_row->addWidget(room_, 1);
    room_row->addWidget(copy_);
    room_row->addWidget(leave_);
    auto* ip_row = new QHBoxLayout;
    ip_row->addWidget(virtual_ip_, 1);
    ip_row->addWidget(lock_);
    auto* layout = new QVBoxLayout(this);
    layout->addLayout(grid);
    layout->addLayout(room_row);
    layout->addLayout(ip_row);
    layout->addWidget(member_count_);
    layout->addWidget(members_, 1);
    layout->addWidget(status_);

    connect(host_, &QPushButton::clicked, this, [this] {
        const Submit host = host_submit(state_, name_->text().toStdString());
        // 방을 만들면 참가하려고 적은 다른 방의 코드를 지운다. 자기 방 코드와 헷갈려 알려 주지 않게 한다.
        if (host.error.empty()) {
            room_input_->clear();
        }
        submit(host);
    });
    connect(join_, &QPushButton::clicked, this, [this] {
        submit(join_submit(state_, name_->text().toStdString(), room_input_->text().toStdString()));
    });
    connect(leave_, &QPushButton::clicked, this, [this] { submit(Submit{{"leave"}, {}}); });
    connect(copy_, &QPushButton::clicked, this,
            [this] { QApplication::clipboard()->setText(to_qt(state_.room_id.view())); });
    // clicked 는 사람의 조작에만 온다. render 의 setChecked 는 내지 않는다.
    connect(lock_, &QCheckBox::clicked, this, [this](bool checked) { submit(lock_submit(checked)); });

    // `[loop]` 는 `[gui]` 를 깨우지 않는다. GUI_POLL_MS 마다 화면 큐를 읽는다 (concurrency.md 6장).
    connect(&timer_, &QTimer::timeout, this, [this] { poll(); });
    timer_.start(static_cast<int>(kGuiPollMs));
    render();
}

void MainWindow::poll() {
    auto latest = ui_.take_latest();
    if (!latest) {
        render_countdowns();
        return;
    }
    state_ = *latest;
    // 창을 닫은 뒤에는 작업 스레드의 항목이 아직 루프의 것이어도 `Closing...` 이다 (ui/view.hpp 머리 표).
    if (closing_ && (state_.phase == Phase::kLoading || state_.phase == Phase::kReady)) {
        state_.phase = Phase::kClosing;
    }
    render();
    if (state_.phase == Phase::kClosed || state_.phase == Phase::kStartupFailed ||
        state_.phase == Phase::kEndedByItself) {
        finish();
    }
}

void MainWindow::render() {
    const Controls c = controls(state_);
    if (state_.name.view() != shown_name_) {
        shown_name_ = std::string(state_.name.view());
        name_->setText(to_qt(shown_name_));
    }
    name_->setEnabled(c.name_edit);
    host_->setEnabled(c.host);
    room_input_->setEnabled(c.join);
    join_->setEnabled(c.join);
    leave_->setEnabled(c.leave);
    copy_->setEnabled(c.copy_room);
    room_->setText(state_.room_id.view().empty() ? QString() : "Room: " + to_qt(state_.room_id.view()));
    const std::string vip = own_virtual_ip_text(state_);
    virtual_ip_->setText(vip.empty() ? QString() : "Your virtual IP: " + to_qt(vip));

    lock_->setVisible(c.host_tools);
    lock_->setEnabled(c.lock);
    lock_->setChecked(state_.locked);
    const std::string count = member_count_text(state_);
    member_count_->setText(to_qt(count));
    member_count_->setVisible(!count.empty());
    render_members();

    if (fail_is_new(shown_fail_seq_, state_)) {
        note_ = fail_text(state_).value_or(std::string());
        shown_fail_seq_ = state_.fail_seq;
    }
    const std::string phase = phase_text(state_);
    status_->setText(to_qt(phase.empty() ? note_ : phase));
}

void MainWindow::render_members() {
    const std::vector<MemberRow> members = member_rows(state_);
    const std::vector<RequestRow> requests = request_rows(state_);
    std::vector<std::string> key;
    for (const MemberRow& row : members) {
        key.push_back(row.name + "|" + row.virtual_ip + "|" + std::string(row.state));
    }
    for (const RequestRow& row : requests) {
        key.push_back(row.name + "|" + std::to_string(row.deadline_ms));
    }
    if (key == shown_rows_) {
        render_countdowns();
        return;
    }
    shown_rows_ = std::move(key);
    countdowns_.clear();
    members_->clearSpans();
    members_->setRowCount(0);  // 칸의 위젯도 지운다
    members_->setRowCount(static_cast<int>(members.size() + requests.size()));
    int i = 0;
    for (const MemberRow& row : members) {
        members_->setItem(i, 0, new QTableWidgetItem(to_qt(row.name)));
        members_->setItem(i, 1, new QTableWidgetItem(to_qt(row.virtual_ip)));
        members_->setItem(i, 2, new QTableWidgetItem(to_qt(row.state)));
        ++i;
    }
    for (const RequestRow& row : requests) {
        members_->setItem(i, 0, new QTableWidgetItem(to_qt(row.name)));
        // 수락 전에는 가상 IP 를 보이지 않는다. 가상 IP 칸과 연결 상태 칸을 합쳐 남은 초와 버튼을 둔다 (ADR 0048).
        members_->setSpan(i, 1, 1, 2);
        auto* cell = new QWidget(members_);
        auto* text = new QLabel(cell);
        text->setMinimumWidth(text->fontMetrics().horizontalAdvance(to_qt(request_state_text(control::kApprovalWindowMs, 0))));
        auto* accept = new QPushButton("Accept", cell);
        auto* reject = new QPushButton("Reject", cell);
        accept->setObjectName("accept");
        reject->setObjectName("reject");
        accept->setCursor(Qt::PointingHandCursor);
        reject->setCursor(Qt::PointingHandCursor);
        const std::string name = row.name;
        connect(accept, &QPushButton::clicked, this, [this, name] { submit(approve_submit(name)); });
        connect(reject, &QPushButton::clicked, this, [this, name] { submit(reject_submit(name)); });
        auto* cell_layout = new QHBoxLayout(cell);
        cell_layout->setContentsMargins(6, 2, 6, 2);
        cell_layout->setSpacing(6);
        cell_layout->addWidget(text, 1);
        cell_layout->addWidget(accept);
        cell_layout->addWidget(reject);
        members_->setCellWidget(i, 1, cell);
        countdowns_.emplace_back(text, row.deadline_ms);
        ++i;
    }
    render_countdowns();
}

void MainWindow::render_countdowns() {
    const auto now = static_cast<Millis>(platform::monotonic_ms());
    for (const auto& [label, deadline] : countdowns_) {
        label->setText(to_qt(request_state_text(deadline, now)));
    }
}

void MainWindow::submit(const Submit& submit) {
    if (!submit.error.empty()) {
        note_ = std::string(submit.error);
        render();
        return;
    }
    note_.clear();
    render();
    for (const auto& line : submit.lines) {
        (void)ui_.send(line);
    }
}

void MainWindow::finish() {
    timer_.stop();
    if (const auto text = dialog_text(state_)) {
        QMessageBox::critical(this, "Sangtachi", to_qt(*text));
    }
    hide();
    QApplication::quit();
}

// 창 닫기는 `quit` 이다 (concurrency.md 7장 GUI 빌드의 종료). 바로 닫지 않고 정리가 끝난 항목이 오면 끝낸다.
void MainWindow::closeEvent(QCloseEvent* event) {
    event->ignore();
    if (closing_) {
        return;
    }
    closing_ = true;
    ui_.request_close();
    if (state_.phase == Phase::kLoading || state_.phase == Phase::kReady) {
        state_.phase = Phase::kClosing;
    }
    render();
}

// 로그오프와 시스템 종료. 이 메시지가 돌아가면 Windows 가 프로세스를 끝낼 수 있으므로 여기서 정리를 기다린다. 메시지는
// Qt 에도 그대로 넘긴다.
bool MainWindow::nativeEvent(const QByteArray& event_type, void* message, qintptr* result) {
    if (event_type == "windows_generic_MSG" && platform::is_session_ending(message)) {
        ui_.end_session();
    }
    return QWidget::nativeEvent(event_type, message, result);
}

}  // namespace sangtachi::ui
