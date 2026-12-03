#include "sangtachi/control/lobby.hpp"

#include "sangtachi/network/endpoint.hpp"
#include "sangtachi/peer/candidates.hpp"
#include "sangtachi/protocol_constants.hpp"
#include "sangtachi/tunnel/packet.hpp"

#include <algorithm>
#include <charconv>
#include <utility>

namespace sangtachi::control {

// ---------------------------------------------------------------- 표준 출력 줄

std::string_view to_token(FailCode code) noexcept {
    switch (code) {
        case FailCode::kStunDiscoveryFailed:        return "STUN_DISCOVERY_FAILED";
        case FailCode::kControlPlaneExchangeFailed: return "CONTROL_PLANE_EXCHANGE_FAILED";
        case FailCode::kHolePunchTimeout:           return "HOLE_PUNCH_TIMEOUT";
        case FailCode::kPeerHandshakeFailed:        return "PEER_HANDSHAKE_FAILED";
        case FailCode::kTunnelDropped:              return "TUNNEL_DROPPED";
    }
    return "CONTROL_PLANE_EXCHANGE_FAILED";
}

// architecture.md 8장 실패 문장 표. 그 표가 출처다. 여기를 고치지 말고 그 표를 고친다.
std::string fail_sentence(FailCode code, FailReason reason, std::string_view peer) {
    if (peer == kNoPeer) {
        peer = {};
    }
    const std::string with = peer.empty() ? std::string() : " " + std::string(peer);
    switch (code) {
        case FailCode::kStunDiscoveryFailed:
            return "Could not find this computer's internet address. Check the network.";
        case FailCode::kControlPlaneExchangeFailed:
            break;
        case FailCode::kHolePunchTimeout:
            return peer.empty() ? "Could not connect directly." : "Could not connect directly to" + with + ".";
        case FailCode::kPeerHandshakeFailed:
            return "Connection" + (peer.empty() ? std::string() : " to" + with) +
                   " opened one way only. Check the firewall.";
        case FailCode::kTunnelDropped:
            return "Connection" + (peer.empty() ? std::string() : " to" + with) + " was lost.";
    }
    switch (reason) {
        case FailReason::kRoomNotFound:      return "Room not found.";
        case FailReason::kRoomEnded:         return "This room has ended.";
        case FailReason::kRoomFull:          return "Room is full.";
        case FailReason::kNameTaken:         return "Name already taken in this room.";
        case FailReason::kRoomLocked:        return "Room is locked.";
        case FailReason::kNotAccepted:       return "The host did not accept you.";
        case FailReason::kHostTimeout:       return "Timed out waiting for the host.";
        case FailReason::kServerUnreachable: return "Could not reach the server.";
        case FailReason::kRateLimited:       return "Too many tries. Wait a moment.";
        case FailReason::kNone:              break;
    }
    return "Could not exchange room information.";
}

namespace {

// 제어 평면 오류에서 사람에게 말할 원인 (architecture.md 8장 실패 문장 표). op 는 그 오류를 받은 연산이다.
FailReason reason_of(Failure failure, http::Op op) noexcept {
    switch (failure) {
        case Failure::kRoomNotFound:
            return op == http::Op::kJoinRoom ? FailReason::kRoomNotFound : FailReason::kRoomEnded;
        case Failure::kRoomExpired: return FailReason::kRoomEnded;
        case Failure::kRoomFull:    return FailReason::kRoomFull;
        case Failure::kNameTaken:   return FailReason::kNameTaken;
        case Failure::kRoomLocked:  return FailReason::kRoomLocked;
        case Failure::kUnauthorized:
            // 수락 전의 플레이어를 서버가 지우는 것은 호스트의 거절뿐이다. 사람의 거절이든 승인 창이 지난 것이든
            // 같다 (control_plane.md 4.6 수락과 거절).
            return op == http::Op::kGetPeers ? FailReason::kNotAccepted : FailReason::kNone;
        case Failure::kRateLimited: return FailReason::kRateLimited;
        case Failure::kTransport:
        case Failure::kInternal:
        case Failure::kUnavailable:
            return FailReason::kServerUnreachable;
        default:
            return FailReason::kNone;
    }
}

}  // namespace

FailCode to_fail_code(peer::SessionFailure failure) noexcept {
    switch (failure) {
        case peer::SessionFailure::kHolePunchTimeout:    return FailCode::kHolePunchTimeout;
        case peer::SessionFailure::kPeerHandshakeFailed: return FailCode::kPeerHandshakeFailed;
        case peer::SessionFailure::kTunnelDropped:       return FailCode::kTunnelDropped;
    }
    return FailCode::kTunnelDropped;
}

std::string fail_line(FailCode code, FailReason reason, std::string_view peer) {
    std::string line = "FAIL ";
    line.append(to_token(code));
    line.push_back(' ');
    // 칸은 늘 있다. 이름이 비면 `-` 다. 이름은 2.7 형식을 지난 값이라 공백이 없다 (architecture.md 3.5).
    line.append(peer.empty() ? kNoPeer : peer);
    line.push_back(' ');
    line.append(fail_sentence(code, reason, peer));
    return line;
}

std::string room_line(std::string_view room_id) {
    std::string line = "ROOM ";
    line.append(room_id);
    return line;
}

// ---------------------------------------------------------------- 로비 명령

namespace {

bool is_blank(char c) noexcept {
    return c == ' ' || c == '\t';
}

// line 의 낱말을 차례로 꺼낸다.
std::string_view next_word(std::string_view& rest) noexcept {
    std::size_t begin = 0;
    while (begin < rest.size() && is_blank(rest[begin])) {
        ++begin;
    }
    std::size_t end = begin;
    while (end < rest.size() && !is_blank(rest[end])) {
        ++end;
    }
    const std::string_view word = rest.substr(begin, end - begin);
    rest.remove_prefix(end);
    return word;
}

}  // namespace

std::optional<LobbyCommand> parse_lobby_command(std::string_view line) {
    std::string_view rest = line;
    const std::string_view head = next_word(rest);

    LobbyCommand command;
    if (head == "host") {
        command.kind = LobbyCommandKind::kHost;
    } else if (head == "join") {
        command.kind = LobbyCommandKind::kJoin;
        command.argument = std::string(next_word(rest));
    } else if (head == "leave") {
        command.kind = LobbyCommandKind::kLeave;
    } else if (head == "name") {
        command.kind = LobbyCommandKind::kName;
        command.argument = std::string(next_word(rest));
    } else if (head == "help") {
        command.kind = LobbyCommandKind::kHelp;
    } else if (head == "approve") {
        command.kind = LobbyCommandKind::kApprove;
        command.argument = std::string(next_word(rest));
    } else if (head == "reject") {
        command.kind = LobbyCommandKind::kReject;
        command.argument = std::string(next_word(rest));
    } else if (head == "lock") {
        command.kind = LobbyCommandKind::kLock;
    } else if (head == "unlock") {
        command.kind = LobbyCommandKind::kUnlock;
    } else {
        return std::nullopt;
    }
    command.extra = !next_word(rest).empty();
    return command;
}

std::optional<LobbyCommand> startup_command(Role role, const std::optional<std::string>& room) {
    switch (role) {
        case Role::Host:
            return LobbyCommand{LobbyCommandKind::kHost, {}, false};
        case Role::Player:
            return LobbyCommand{LobbyCommandKind::kJoin, room.value_or(std::string()), false};
        case Role::None:
            return std::nullopt;
    }
    return std::nullopt;
}

// ---------------------------------------------------------------- 행동 묶음

// 한 사건이 만든 행동. SubmitRequest 는 하나만 들고 있다가 맨 끝에 붙인다 (머리의 통합 계약).
class Lobby::Batch {
public:
    void push(LobbyAction action) { actions_.push_back(std::move(action)); }

    void log(LogLevel level, std::string_view event, std::vector<LogField> fields = {}) {
        actions_.push_back(LogLine{level, event, std::move(fields)});
    }

    // 미결 요청이 하나라서 한 사건이 둘을 보낼 일은 없다. Lobby::submit 이 미결을 먼저 본다.
    void set_submit(SubmitRequest request) { submit_ = std::move(request); }

    [[nodiscard]] LobbyActions finish() && {
        if (submit_) {
            actions_.push_back(std::move(*submit_));
        }
        return std::move(actions_);
    }

private:
    LobbyActions actions_;
    std::optional<SubmitRequest> submit_;
};

namespace {

std::string_view command_token(LobbyCommandKind kind) noexcept {
    switch (kind) {
        case LobbyCommandKind::kHost:  return "host";
        case LobbyCommandKind::kJoin:  return "join";
        case LobbyCommandKind::kLeave: return "leave";
        case LobbyCommandKind::kName:  return "name";
        case LobbyCommandKind::kHelp:  return "help";
        case LobbyCommandKind::kApprove: return "approve";
        case LobbyCommandKind::kReject:  return "reject";
        case LobbyCommandKind::kLock:    return "lock";
        case LobbyCommandKind::kUnlock:  return "unlock";
    }
    return "host";
}

std::vector<LogField> rejected_fields(std::string_view reason, LobbyCommandKind kind) {
    std::vector<LogField> fields;
    fields.push_back(field("reason", reason));
    fields.push_back(field("command", command_token(kind)));
    return fields;
}

}  // namespace

std::string_view rejected_guide(std::string_view reason) noexcept {
    if (reason == "in_lobby")        return "  You are not in a room.";
    if (reason == "not_in_lobby")    return "  Not available while in a room. Type leave first.";
    if (reason == "request_pending") return "  Still working on the previous request. Try again in a moment.";
    if (reason == "extra_argument")  return "  Too many words. Type help to see how to use it.";
    if (reason == "missing_room")    return "  Type the room code after join.";
    if (reason == "bad_room")        return "  A room code is 6 characters. Check the code and try again.";
    if (reason == "missing_name")    return "  Type the new name after name.";
    if (reason == "bad_name")        return "  A name is 1-16 letters, digits or _.";
    if (reason == "not_host")        return "  Only the host of a room can do that.";
    if (reason == "no_request")      return "  There is no join request from that name.";
    if (reason == "room_closed")     return "  The room is not open on the server.";
    return "  That command is not available now. Type help to see the commands.";
}

namespace {

constexpr std::string_view kRule = "  ==================================================";

std::vector<LogField> op_fields(http::Op op) {
    std::vector<LogField> fields;
    fields.push_back(field("op", http::op_name(op)));
    return fields;
}

// op 가 어느 응답 형을 갖는가. ControlReply::reply 의 자리 번호다.
std::size_t reply_index(http::Op op) noexcept {
    switch (op) {
        case http::Op::kCreateRoom:
        case http::Op::kJoinRoom:          return 0;
        case http::Op::kRegisterCandidate: return 1;
        case http::Op::kGetPeers:          return 2;
        case http::Op::kHostReport:        return 3;
    }
    return 0;
}

constexpr std::size_t kMaxOthers = protocol::kMaxPeers - 1;
constexpr Millis kHostReportOpenMs = Millis{kHostReportOpenS} * 1000;
constexpr Millis kHostReportFullMs = Millis{kHostReportFullS} * 1000;

// 플레이어의 get_peers 성공 응답은 상대가 정확히 하나다 (4.5 응답 표). 아니면 형이 틀린
// 성공이고 전송 오류다 (3.5 의 7번). 호스트가 부르면 길이가 다르므로 ops 의 해석이 아니라 여기서 본다.
Reply<Peers> as_player_reply(const Reply<Peers>& reply) {
    if (reply.outcome == Outcome::kSuccess && reply.value && reply.value->peers.size() != 1) {
        return transport_failure<Peers>();
    }
    return reply;
}

std::string peer_timer(std::string_view prefix, std::uint32_t peer_id) {
    std::string name(prefix);
    name.append(std::to_string(peer_id));
    return name;
}

std::string punch_timer(std::uint32_t peer_id) {
    return peer_timer(kPunchTimerPrefix, peer_id);
}

std::string approval_timer(std::uint32_t peer_id) {
    return peer_timer(kApprovalTimerPrefix, peer_id);
}

// `<prefix><10진수>` 의 peer_id. 형식이 아니면 비어 있다.
std::optional<std::uint32_t> timer_peer(std::string_view name, std::string_view prefix) noexcept {
    if (name.substr(0, prefix.size()) != prefix) {
        return std::nullopt;
    }
    const std::string_view digits = name.substr(prefix.size());
    if (digits.empty()) {
        return std::nullopt;
    }
    for (const char ch : digits) {
        if (ch < '0' || ch > '9') {
            return std::nullopt;
        }
    }
    std::uint32_t value = 0;
    const auto [ptr, ec] = std::from_chars(digits.data(), digits.data() + digits.size(), value);
    if (ec != std::errc() || ptr != digits.data() + digits.size()) {
        return std::nullopt;
    }
    return value;
}

std::vector<network::Endpoint> endpoints(const std::vector<Candidate>& candidates) {
    std::vector<network::Endpoint> out;
    out.reserve(candidates.size());
    for (const Candidate& c : candidates) {
        out.push_back(c.endpoint);
    }
    return out;
}

bool contains(const std::vector<std::uint32_t>& ids, std::uint32_t id) noexcept {
    return std::find(ids.begin(), ids.end(), id) != ids.end();
}

// 방 안의 이름 유일성은 대소문자를 무시한다 (control_plane.md 2.7). 이름은 ASCII 다.
bool same_name(std::string_view a, std::string_view b) noexcept {
    const auto lower = [](char c) { return c >= 'A' && c <= 'Z' ? static_cast<char>(c - 'A' + 'a') : c; };
    return a.size() == b.size() &&
           std::equal(a.begin(), a.end(), b.begin(), [&](char x, char y) { return lower(x) == lower(y); });
}

}  // namespace

std::string_view to_token(LobbyRole role) noexcept {
    switch (role) {
        case LobbyRole::kHost:   return "host";
        case LobbyRole::kPlayer: return "player";
        case LobbyRole::kNone:   return "none";
    }
    return "none";
}

// ---------------------------------------------------------------- Lobby

Lobby::Lobby(NonceSource nonce, std::string name, LobbyClock clock, CandidateCollector collect,
             RetryDelay retry_delay, KeySource keys)
    : nonce_(std::move(nonce)),
      keys_(std::move(keys)),
      clock_(std::move(clock)),
      collect_(std::move(collect)),
      retry_delay_(std::move(retry_delay)),
      name_(std::move(name)) {}

Millis Lobby::now() const {
    return clock_ ? clock_() : 0;
}

std::uint64_t seconds_left(Millis deadline_ms, Millis now_ms) noexcept {
    return deadline_ms > now_ms ? (deadline_ms - now_ms + 999) / 1000 : 0;
}

LobbyActions Lobby::on_start() {
    Batch out;
    show_lobby_guide(out);
    return std::move(out).finish();
}

void Lobby::reject(Batch& out, std::string_view reason, LobbyCommandKind kind) {
    out.log(LogLevel::Warn, "console.rejected", rejected_fields(reason, kind));
    out.push(GuideLine{std::string(rejected_guide(reason))});
}

void Lobby::show_lobby_guide(Batch& out) const {
    out.push(GuideLine{std::string(kRule)});
    out.push(GuideLine{"   Sangtachi lobby  |  Name: " + name_});
    out.push(GuideLine{std::string(kRule)});
    out.push(GuideLine{"    host           Create a room"});
    out.push(GuideLine{"    join <code>    Join a room"});
    out.push(GuideLine{"    name <name>    Change your name (1-16 letters, digits or _)"});
    out.push(GuideLine{"    help           Show this help"});
    out.push(GuideLine{"    quit           Exit"});
}

void Lobby::show_room_guide(Batch& out) const {
    std::string title = "   Room " + (room_id_.empty() ? std::string("(joining)") : room_id_) +
                        "  |  Name: " + name_;
    if (local_vip_ != 0) {
        title += "  |  Virtual IP: " + network::format_ipv4(local_vip_);
    }
    out.push(GuideLine{std::string(kRule)});
    out.push(GuideLine{std::move(title)});
    out.push(GuideLine{std::string(kRule)});
    if (role_ == LobbyRole::kHost) {
        out.push(GuideLine{locked_ ? "   The room is locked. New players cannot join."
                                   : "   The room is open. New players need your approval."});
        const Millis t = now();
        for (const JoinRequest& request : join_requests()) {
            out.push(GuideLine{"   Join request: " + request.name + " (" +
                               std::to_string(seconds_left(request.deadline_ms, t)) + " s left)"});
        }
        out.push(GuideLine{"    approve <name> Let a player in"});
        out.push(GuideLine{"    reject <name>  Turn a player away"});
        out.push(GuideLine{"    lock           Stop new players from joining"});
        out.push(GuideLine{"    unlock         Let new players ask to join again"});
    }
    out.push(GuideLine{"    leave          Leave the room and go back to the lobby"});
    out.push(GuideLine{"    help           Show this help"});
    out.push(GuideLine{"    quit           Exit"});
}

std::size_t Lobby::active_pairs() const noexcept {
    std::size_t n = 0;
    for (const auto& [id, pair] : pairs_) {
        n += pair.active ? 1 : 0;
    }
    return n;
}

bool Lobby::owns_timer(std::string_view name) noexcept {
    return name == kRetryTimer || name == kPollTimer || name == kDeadlineTimer ||
           name == kHostReportTimer || timer_peer(name, kPunchTimerPrefix).has_value() ||
           timer_peer(name, kApprovalTimerPrefix).has_value();
}

LobbyActions Lobby::on_command(const LobbyCommand& command) {
    Batch out;
    const LobbyCommandKind kind = command.kind;

    // help 는 언제나 받는다. 요청을 보내지 않는다 (architecture.md 3.5 로비 명령 표).
    if (kind == LobbyCommandKind::kHelp) {
        if (command.extra) {
            reject(out, "extra_argument", kind);
        } else if (in_lobby()) {
            show_lobby_guide(out);
        } else {
            show_room_guide(out);
        }
        return std::move(out).finish();
    }

    if (kind == LobbyCommandKind::kLeave) {
        // leave 는 로비가 아닐 때만 받는다 (architecture.md 3.5 로비 명령 표).
        if (in_lobby()) {
            reject(out, "in_lobby", kind);
            return std::move(out).finish();
        }
        if (command.extra) {
            reject(out, "extra_argument", kind);
            return std::move(out).finish();
        }
        // 세션 없이 끝나는 시도는 수립 줄 ABORTED 다. 세션의 줄은 LeaveRoom 이 닫는 전이가 쓴다.
        record_unfinished(out, "ABORTED");
        end_attempt(out, "leave");
        return std::move(out).finish();
    }

    if (kind == LobbyCommandKind::kName) {
        on_name(out, command);
        return std::move(out).finish();
    }

    if (kind == LobbyCommandKind::kApprove || kind == LobbyCommandKind::kReject ||
        kind == LobbyCommandKind::kLock || kind == LobbyCommandKind::kUnlock) {
        on_host_command(out, command);
        return std::move(out).finish();
    }

    // host 와 join 은 로비에 있고 미결 제어 요청이 없을 때만 받는다.
    if (!in_lobby()) {
        reject(out, "not_in_lobby", kind);
        return std::move(out).finish();
    }
    if (pending_) {
        reject(out, "request_pending", kind);
        return std::move(out).finish();
    }
    if (command.extra) {
        reject(out, "extra_argument", kind);
        return std::move(out).finish();
    }

    if (kind == LobbyCommandKind::kHost) {
        start_attempt(out, LobbyRole::kHost, {});
        return std::move(out).finish();
    }

    // join. 방 코드의 형식 검사는 --room 과 같다 (control_plane.md 2.1). 친 값은 로그에 싣지 않는다.
    if (command.argument.empty()) {
        reject(out, "missing_room", kind);
        return std::move(out).finish();
    }
    if (!is_room_id_input(command.argument)) {
        reject(out, "bad_room", kind);
        return std::move(out).finish();
    }
    start_attempt(out, LobbyRole::kPlayer, command.argument);
    return std::move(out).finish();
}

void Lobby::start_attempt(Batch& out, LobbyRole role, std::string_view room) {
    role_ = role;
    stage_ = LobbyStage::kIssuing;
    {
        std::vector<LogField> fields;
        fields.push_back(field("role", to_token(role)));
        out.log(LogLevel::Info, "attempt.start", std::move(fields));
    }

    // 한 참가에 한 값이다. 재시도에는 같은 본문을 다시 보내므로 값이 바뀌지 않는다 (2.4).
    const std::optional<ClientNonce> nonce = nonce_ ? nonce_() : std::nullopt;
    // 키 쌍도 참가마다 하나다 (protocol.md 4.6 키). register_candidate 가 공개키를 싣는다.
    key_ = keys_ ? keys_() : tunnel::generate_key_pair();
    if (!nonce || !key_) {
        fail(out, FailCode::kControlPlaneExchangeFailed);
        return;
    }
    std::optional<std::string> body;
    // 이름은 시도를 시작하는 이 순간의 값이다. 재시도는 같은 본문이라 이름도 같다 (8.3).
    if (role == LobbyRole::kHost) {
        request_op_ = http::Op::kCreateRoom;
        body = create_room_body(*nonce, name_);
    } else {
        request_op_ = http::Op::kJoinRoom;
        body = join_room_body(room, *nonce, name_);
    }
    if (!body) {
        fail(out, FailCode::kControlPlaneExchangeFailed);
        return;
    }
    request_body_ = std::move(*body);
    tries_ = 0;
    send_or_defer_request(out);
}

void Lobby::on_name(Batch& out, const LobbyCommand& command) {
    const LobbyCommandKind kind = command.kind;
    // name 은 로비에 있을 때 받는다. 미결 요청은 보지 않는다. 요청을 보내지 않기 때문이다
    // (architecture.md 3.5 로비 명령 표).
    if (!in_lobby()) {
        reject(out, "not_in_lobby", kind);
        return;
    }
    if (command.extra) {
        reject(out, "extra_argument", kind);
        return;
    }
    if (command.argument.empty()) {
        reject(out, "missing_name", kind);
        return;
    }
    // 형식 검사는 --name 과 같다 (control_plane.md 2.7). 틀리면 이름을 바꾸지 않는다.
    if (!tunnel::is_valid_name(command.argument)) {
        reject(out, "bad_name", kind);
        return;
    }
    name_ = command.argument;
    std::vector<LogField> fields;
    fields.push_back(field("name", std::string_view(name_)));
    out.log(LogLevel::Info, "lobby.name", std::move(fields));
    out.push(GuideLine{"  Name changed: " + name_});
}

void Lobby::on_host_command(Batch& out, const LobbyCommand& command) {
    const LobbyCommandKind kind = command.kind;
    // 받는 때는 호스트로 방에 있을 때다 (architecture.md 3.5 방의 호스트 명령). 미결 요청이 있어도 받는다. 호출은 그
    // 응답 직후에 나간다 (send_host_report).
    if (in_lobby() || role_ != LobbyRole::kHost) {
        reject(out, "not_host", kind);
        return;
    }
    if (command.extra) {
        reject(out, "extra_argument", kind);
        return;
    }

    if (kind == LobbyCommandKind::kLock || kind == LobbyCommandKind::kUnlock) {
        if (!reporting_) {
            reject(out, "room_closed", kind);
            return;
        }
        const bool lock = kind == LobbyCommandKind::kLock;
        if (locked_ == lock) {
            // 이미 그 상태면 아무것도 하지 않는다 (architecture.md 3.5).
            out.push(GuideLine{lock ? "  The room is already locked." : "  The room is already open."});
            return;
        }
        locked_ = lock;
        std::vector<LogField> fields;
        fields.push_back(field("locked", lock ? std::string_view("true") : std::string_view("false")));
        out.log(LogLevel::Info, "admission.lock", std::move(fields));
        out.push(GuideLine{lock ? "  Room locked. New players cannot join."
                                : "  Room unlocked. New players can ask to join."});
        send_host_report(out);
        return;
    }

    if (command.argument.empty()) {
        reject(out, "missing_name", kind);
        return;
    }
    // 이름은 받은 때 마지막 응답의 peers 에서 peer_id 로 바꾼다. 그 뒤는 peer_id 로 한다 (architecture.md 3.5).
    const auto it = std::find_if(last_peers_.begin(), last_peers_.end(), [&](const PeerView& peer) {
        return is_request(peer) && same_name(peer.name, command.argument);
    });
    if (it == last_peers_.end()) {
        reject(out, "no_request", kind);
        return;
    }
    const std::uint32_t peer_id = it->peer_id;
    const std::string name = it->name;
    disarm(out, approval_timer(peer_id));
    if (kind == LobbyCommandKind::kApprove) {
        approved_.push_back(peer_id);
        std::vector<LogField> fields;
        fields.push_back(field("peer_id", std::uint64_t{peer_id}));
        out.log(LogLevel::Info, "admission.approve", std::move(fields));
        out.push(GuideLine{"  Approved " + name + "."});
        // 수락은 명부의 변화다. 다음 응답을 기다리지 않는다 (protocol.md 5.7 보내는 시점).
        if (stage_ == LobbyStage::kSettled) {
            push_roster(out);
        }
        send_host_report(out);
        return;
    }
    out.push(GuideLine{"  Rejected " + name + "."});
    refuse(out, peer_id, "host");
}

void Lobby::push_roster(Batch& out) const {
    // 명부에는 수락한 상대만 넣는다 (protocol.md 5.7). ready 가 참이거나 수락 목록에 든 것이다.
    std::vector<tunnel::RosterPeer> roster;
    roster.reserve(last_peers_.size());
    for (const PeerView& peer : last_peers_) {
        if (peer.ready || contains(approved_, peer.peer_id)) {
            roster.push_back(tunnel::RosterPeer{peer.peer_id, peer.virtual_ip, peer.name});
        }
    }
    out.push(SetRosterPeers{std::move(roster)});
}

void Lobby::refuse(Batch& out, std::uint32_t peer_id, std::string_view by) {
    // 요청은 마지막 응답의 peers 에 있던 상대이고, 보고하지 못한 reject 도 그 안에 있다(on_host_report). 그래서
    // MAX_PEERS - 1 을 넘지 않는다.
    if (!contains(rejected_, peer_id)) {
        rejected_.push_back(peer_id);
    }
    if (!contains(refused_, peer_id)) {
        refused_.push_back(peer_id);
    }
    std::vector<LogField> fields;
    fields.push_back(field("peer_id", std::uint64_t{peer_id}));
    fields.push_back(field("by", by));
    out.log(LogLevel::Info, "admission.reject", std::move(fields));
    send_host_report(out);
}

bool Lobby::is_request(const PeerView& peer) const noexcept {
    return !peer.ready && !contains(approved_, peer.peer_id) && !contains(refused_, peer.peer_id);
}

std::vector<JoinRequest> Lobby::join_requests() const {
    std::vector<JoinRequest> requests;
    for (const PeerView& peer : last_peers_) {
        if (is_request(peer)) {
            // 승인 창은 그 상대를 처음 본 응답에서 걸었다. 같은 응답이 first_seen_ 을 정했다.
            requests.push_back(JoinRequest{peer.peer_id, peer.name, first_seen_.at(peer.peer_id) + kApprovalWindowMs});
        }
    }
    return requests;
}

Millis Lobby::report_interval() const noexcept {
    const bool unready = std::any_of(last_peers_.begin(), last_peers_.end(),
                                     [](const PeerView& peer) { return !peer.ready; });
    const bool full = last_peers_.size() >= kMaxOthers;
    if (!full || unready || !departed_.empty() || !rejected_.empty() || !approved_.empty()) {
        return kHostReportOpenMs;
    }
    return kHostReportFullMs;
}

void Lobby::submit(Batch& out, http::Op op, std::string body, std::vector<std::uint32_t> departed,
                   std::vector<std::uint32_t> reject) {
    pending_ = Pending{op, false, std::move(departed), std::move(reject)};
    out.set_submit(SubmitRequest{op, std::move(body), peer_id_});
}

void Lobby::send_or_defer_request(Batch& out) {
    if (pending_) {
        request_due_ = true;
        return;
    }
    request_due_ = false;
    ++tries_;
    submit(out, request_op_, request_body_);
}

void Lobby::send_host_report(Batch& out) {
    if (pending_) {
        report_due_ = true;
        return;
    }
    report_due_ = false;
    // 보고하지 못한 departed 와 reject 를 전부 싣는다 (control_plane.md 4.6). 성공 응답에서 실었던 것을 뺀다.
    std::optional<std::string> body =
        host_report_body(room_id_, peer_id_, *token_, departed_, approved_, rejected_, locked_);
    if (!body) {
        fail(out, FailCode::kControlPlaneExchangeFailed);
        return;
    }
    // 주기는 매 송신에서 다시 센다 (protocol.md 11장 타이머).
    disarm(out, kHostReportTimer);
    arm(out, kHostReportTimer, report_interval());
    submit(out, http::Op::kHostReport, std::move(*body), departed_, rejected_);
}

void Lobby::run_due(Batch& out) {
    if (pending_ || in_lobby()) {
        return;
    }
    if (request_due_) {
        send_or_defer_request(out);
        return;
    }
    if (report_due_ && reporting_) {
        send_host_report(out);
    }
}

void Lobby::retry_or_fail(Batch& out, Failure failure) {
    if (tries_ < kMaxTries) {
        arm(out, kRetryTimer, retry_delay_ ? retry_delay_() : kRetryIntervalMs);
        return;
    }
    fail(out, FailCode::kControlPlaneExchangeFailed, reason_of(failure, request_op_));
}

void Lobby::fail(Batch& out, FailCode code, FailReason reason) {
    if (role_ == LobbyRole::kHost && stage_ == LobbyStage::kSettled) {
        // 방을 세운 호스트의 제어 평면 실패는 시도가 아니라 방의 일이다 (control_plane.md 4.6 오류 표,
        // concurrency.md 7장 로비 "호스트는 방을 세우기 전만").
        end_room(out);
        return;
    }
    print_fail(out, code, reason);
    if (code != FailCode::kStunDiscoveryFailed) {
        // STUN 실패의 session.failed 는 StunClient 가 이미 냈다 (network/stun_client.hpp).
        std::vector<LogField> fields;
        fields.push_back(field("code", to_token(code)));
        out.log(LogLevel::Error, "session.failed", std::move(fields));
    }
    record_unfinished(out, to_token(code));
    end_attempt(out, "failed");
}

void Lobby::print_fail(Batch& out, FailCode code, FailReason reason, std::string_view peer) {
    out.push(PrintLine{fail_line(code, reason, peer), true});
    out.push(GuideLine{"  " + fail_sentence(code, reason, peer)});
    ++fail_count_;
    last_fail_ = LastFail{code, reason, std::string(peer)};
}

void Lobby::record_unfinished(Batch& out, std::string_view result) {
    if (role_ == LobbyRole::kPlayer && pairs_.empty()) {
        out.push(RecordAttempt{role_, host_peer_, result, facts(std::nullopt)});
    } else if (role_ == LobbyRole::kHost && stage_ != LobbyStage::kSettled) {
        out.push(RecordAttempt{role_, std::nullopt, result, facts(std::nullopt)});
    }
}

AttemptFacts Lobby::facts(std::optional<bool> same_lan) const {
    AttemptFacts f;
    f.room_id = room_id_;
    f.self_peer_id = peer_id_;
    if (stun_view_) {
        f.local_differs_public = stun_view_->local_differs_public;
        f.stun_same_endpoint = stun_view_->stun_same_endpoint;
    }
    f.same_lan = same_lan;
    return f;
}

void Lobby::end_room(Batch& out) {
    if (room_ended_) {
        return;
    }
    room_ended_ = true;
    print_fail(out, FailCode::kControlPlaneExchangeFailed, FailReason::kRoomEnded);
    {
        std::vector<LogField> fields;
        fields.push_back(field("code", to_token(FailCode::kControlPlaneExchangeFailed)));
        out.log(LogLevel::Error, "session.failed", std::move(fields));
    }
    // host_report 와 승인 창만 멈춘다. 남은 세션의 타이머는 그대로 돈다 (protocol.md 11장). 보고할 수 없으므로 참가
    // 요청도 지운다.
    reporting_ = false;
    report_due_ = false;
    disarm(out, kHostReportTimer);
    const std::vector<std::string> names = armed_;
    for (const std::string& name : names) {
        if (timer_peer(name, kApprovalTimerPrefix)) {
            disarm(out, name);
        }
    }
    last_peers_.clear();
    approved_.clear();
    rejected_.clear();
    refused_.clear();
    if (active_pairs() == 0) {
        end_attempt(out, "room_ended");
    }
}

void Lobby::end_attempt(Batch& out, std::string_view reason, bool leave_room) {
    // 시도의 타이머를 전부 지운다 (protocol.md 11장 "시도가 끝나면 그 시도의 타이머를 전부 지운다").
    while (!armed_.empty()) {
        const std::string name = armed_.back();
        disarm(out, name);
    }
    if (stage_ == LobbyStage::kStun) {
        out.push(CancelStun{});
    }
    // 미결 요청은 끝까지 간다. 그 응답은 버린다 (concurrency.md 8장).
    if (pending_) {
        pending_->orphaned = true;
    }
    request_due_ = false;
    report_due_ = false;
    reporting_ = false;
    request_body_.clear();
    tries_ = 0;
    room_id_.clear();
    peer_id_ = 0;
    token_.reset();
    key_.reset();
    last_peers_.clear();
    approved_.clear();
    rejected_.clear();
    refused_.clear();
    locked_ = false;
    announced_.clear();
    departed_.clear();
    first_seen_.clear();
    room_ended_ = false;
    local_vip_ = 0;
    stun_started_ = 0;
    stun_view_.reset();
    host_peer_.reset();
    pairs_.clear();
    role_ = LobbyRole::kNone;
    stage_ = LobbyStage::kLobby;
    // 로비로 가는 것이 곧 방을 떠나는 것이다 (머리의 "로비로 가는 계기").
    if (leave_room) {
        out.push(LeaveRoom{});
    }

    std::vector<LogField> fields;
    fields.push_back(field("reason", reason));
    out.log(LogLevel::Info, "attempt.end", std::move(fields));
    // 종료 중에는 안내를 내지 않는다. 사용자가 더 칠 명령이 없다.
    if (reason != "shutdown") {
        show_lobby_guide(out);
    }
}

void Lobby::arm(Batch& out, std::string_view name, Millis delay_ms) {
    if (armed(name)) {
        out.push(CancelTimer{std::string(name)});
    } else {
        armed_.emplace_back(name);
    }
    out.push(ArmTimer{std::string(name), delay_ms});
}

void Lobby::disarm(Batch& out, std::string_view name) {
    if (!armed(name)) {
        return;
    }
    const std::string copy(name);  // name 이 armed_ 의 원소를 가리킬 수 있다
    forget_armed(copy);
    out.push(CancelTimer{copy});
}

bool Lobby::armed(std::string_view name) const noexcept {
    return std::find(armed_.begin(), armed_.end(), name) != armed_.end();
}

void Lobby::forget_armed(std::string_view name) noexcept {
    armed_.erase(std::remove(armed_.begin(), armed_.end(), name), armed_.end());
}

LobbyActions Lobby::on_submit_dropped() {
    Batch out;
    if (!pending_) {
        return std::move(out).finish();
    }
    const bool orphaned = pending_->orphaned;
    pending_.reset();
    // 요청 큐가 차면 그 시도를 CONTROL_PLANE_EXCHANGE_FAILED 로 끝낸다 (concurrency.md 8장).
    if (!orphaned && !in_lobby()) {
        fail(out, FailCode::kControlPlaneExchangeFailed);
    }
    return std::move(out).finish();
}

LobbyActions Lobby::on_reply(const ControlReply& reply) {
    Batch out;
    if (!pending_) {
        out.log(LogLevel::Warn, "control.unexpected_reply", op_fields(reply.op));
        return std::move(out).finish();
    }
    const Pending pending = *pending_;
    pending_.reset();

    if (pending.op != reply.op || reply.reply.index() != reply_index(pending.op)) {
        out.log(LogLevel::Warn, "control.reply_mismatch", op_fields(pending.op));
        if (!pending.orphaned && !in_lobby()) {
            fail(out, FailCode::kControlPlaneExchangeFailed);
        }
        run_due(out);
        return std::move(out).finish();
    }

    if (pending.orphaned) {
        // 끝난 시도의 응답이다. 반영하지 않고 ROOM 줄도 내지 않는다 (concurrency.md 8장).
        out.log(LogLevel::Info, "control.discarded", op_fields(reply.op));
        return std::move(out).finish();
    }

    // 플레이어만 get_peers 를 부른다 (8.4 의 7번). 그 응답의 길이 규칙을 control.result 보다 먼저 본다.
    ControlReply checked = reply;
    if (reply.op == http::Op::kGetPeers) {
        checked.reply = as_player_reply(std::get<2>(reply.reply));
    }

    std::visit(
        [&](const auto& r) {
            out.log(r.outcome == Outcome::kSuccess ? LogLevel::Info : LogLevel::Warn,
                    "control.result", control_result_fields(reply.op, r.outcome, r.failure));
        },
        checked.reply);

    switch (reply.op) {
        case http::Op::kCreateRoom:
        case http::Op::kJoinRoom:
            on_issued(out, std::get<0>(checked.reply));
            break;
        case http::Op::kRegisterCandidate:
            on_registered(out, std::get<1>(checked.reply));
            break;
        case http::Op::kGetPeers:
            on_peers(out, std::get<2>(checked.reply));
            break;
        case http::Op::kHostReport:
            on_host_report(out, std::get<3>(checked.reply), pending);
            break;
    }
    run_due(out);
    return std::move(out).finish();
}

void Lobby::on_issued(Batch& out, const Reply<Issued>& reply) {
    if (reply.outcome == Outcome::kTransient) {
        retry_or_fail(out, reply.failure);
        return;
    }
    if (reply.outcome != Outcome::kSuccess || !reply.value) {
        fail(out, FailCode::kControlPlaneExchangeFailed, reason_of(reply.failure, request_op_));
        return;
    }
    const Issued& issued = *reply.value;
    // 응답의 room_id 는 정규화된 값이다. 이후 이 값을 쓴다 (4.3).
    room_id_ = issued.room_id;
    peer_id_ = issued.peer_id;
    local_vip_ = issued.virtual_ip;
    token_ = issued.peer_token;
    request_body_.clear();
    tries_ = 0;

    out.push(PrintLine{room_line(room_id_)});
    if (role_ == LobbyRole::kHost) {
        out.push(GuideLine{"  Room created. Share the room code above with the other players."});
    } else {
        out.push(GuideLine{"  Joined the room. Waiting for the host to accept you..."});
    }
    out.push(GuideLine{"  Your virtual IP: " + network::format_ipv4(local_vip_) + ". Type leave to leave the room, quit to exit."});
    out.push(AssignAddress{local_vip_});
    if (role_ == LobbyRole::kHost) {
        // host_report 는 create_room 성공 응답에서 시작한다 (protocol.md 11장, 8.4).
        reporting_ = true;
        arm(out, kHostReportTimer, kHostReportOpenMs);
    }
    stage_ = LobbyStage::kStun;
    // 플레이어 수립 시간의 기점이다 (architecture.md 9장 수립 시간).
    stun_started_ = now();
    out.push(StartStun{});
}

LobbyActions Lobby::on_stun_done(bool ok, std::span<const network::StunMapping> mappings) {
    Batch out;
    if (stage_ != LobbyStage::kStun) {
        return std::move(out).finish();  // 끝난 시도의 결과다
    }
    // STUN 단계는 끝났다. 이 뒤에 시도가 끝나도 CancelStun 을 내지 않는다.
    stage_ = LobbyStage::kRegistering;
    if (!ok || mappings.empty()) {
        fail(out, FailCode::kStunDiscoveryFailed);
        return std::move(out).finish();
    }

    // 반사 후보와 로컬 후보를 10.1 등록 목록으로 만든다. 수집은 본문을 만들기 직전의 한 번이다
    // (protocol.md 10.1 수집 시점). 8개를 넘으면 클라이언트가 먼저 자른다 (8.4 의 6번).
    std::vector<network::Endpoint> reflexive;
    reflexive.reserve(mappings.size());
    for (const network::StunMapping& mapping : mappings) {
        reflexive.push_back(mapping.mapped);
    }
    const CollectedCandidates collected =
        collect_ ? collect_(reflexive)
                 : CollectedCandidates{peer::registration_list(reflexive, {}, std::nullopt, 0), {}};
    // 텔레메트리의 두 NAT 관측 (architecture.md 6.3 `establish` 에만 있는 필드). 로컬 주소는 등록 목록이 아니라
    // 수집한 전부와 비교한다. 공인 IP 를 가진 기기에서는 같은 엔드포인트의 로컬 후보가 등록 목록에서 빠진다.
    StunView view;
    view.public_ip = mappings[0].mapped.address();
    view.stun_same_endpoint = mappings.size() >= 2 && mappings[0].mapped == mappings[1].mapped;
    view.local_differs_public = std::find(collected.local_addresses.begin(), collected.local_addresses.end(),
                                          view.public_ip) == collected.local_addresses.end();
    stun_view_ = view;
    std::optional<std::string> body =
        register_candidate_body(room_id_, peer_id_, *token_, collected.registration, key_->public_key);
    if (!body) {
        fail(out, FailCode::kControlPlaneExchangeFailed);
        return std::move(out).finish();
    }
    request_op_ = http::Op::kRegisterCandidate;
    request_body_ = std::move(*body);
    tries_ = 0;
    send_or_defer_request(out);
    return std::move(out).finish();
}

void Lobby::on_registered(Batch& out, const Reply<Registered>& reply) {
    if (reply.outcome == Outcome::kTransient) {
        retry_or_fail(out, reply.failure);
        return;
    }
    if (reply.outcome != Outcome::kSuccess || !reply.value) {
        fail(out, FailCode::kControlPlaneExchangeFailed, reason_of(reply.failure, http::Op::kRegisterCandidate));
        return;
    }
    if (reply.value->rejected != 0) {
        std::vector<LogField> fields;
        fields.push_back(field("rejected", std::uint64_t{reply.value->rejected}));
        out.log(LogLevel::Warn, "control.candidates_rejected", std::move(fields));
    }
    request_body_.clear();
    tries_ = 0;

    if (role_ == LobbyRole::kHost) {
        // 방을 세웠다 (concurrency.md 7장 로비: 방을 세운 시점은 register_candidate 성공).
        // ROSTER 의 generation 은 이때 0 이다 (ADR 0023). 멤버는 다음 host_report 응답이 넣는다.
        stage_ = LobbyStage::kSettled;
        out.push(StartRoster{tunnel::RosterPeer{peer_id_, local_vip_, name_}});
        return;
    }
    // 폴링 간격과 마감은 이 성공 응답에서 센다 (protocol.md 11장, 8.4 의 7번).
    stage_ = LobbyStage::kPolling;
    arm(out, kPollTimer, kGetPeersPollMs);
    arm(out, kDeadlineTimer, kGetPeersDeadlineMs);
}

void Lobby::on_peers(Batch& out, const Reply<Peers>& reply) {
    if (reply.outcome == Outcome::kTransient) {
        // 재시도 규칙이 따로 없다. 다음 폴링이 곧 재시도다 (8.3).
        arm(out, kPollTimer, kGetPeersPollMs);
        return;
    }
    if (reply.outcome != Outcome::kSuccess || !reply.value) {
        fail(out, FailCode::kControlPlaneExchangeFailed, reason_of(reply.failure, http::Op::kGetPeers));
        return;
    }
    // 길이는 on_reply 가 이미 1 로 확인했다 (as_player_reply).
    const std::vector<PeerView>& peers = reply.value->peers;
    // 준비 전 응답도 호스트의 peer_id 를 싣는다. 기록 줄의 `peer` 다 (architecture.md 9장 상대).
    host_peer_ = peers.front().peer_id;
    if (is_punch_ready(peers.front())) {
        // 8.4 의 8번과 9번. control.peers 한 줄을 내고 폴링을 멈추고 세션을 연다.
        out.log(LogLevel::Info, "control.peers", control_peers_fields(peers.front()));
        disarm(out, kDeadlineTimer);
        disarm(out, kPollTimer);
        stage_ = LobbyStage::kSettled;
        open_pair(out, peers.front(), stun_started_);
        return;
    }
    // 준비 전이거나, 준비인데 위생 뒤 후보가 없다. 폴링을 계속한다 (4.5, 8.4).
    arm(out, kPollTimer, kGetPeersPollMs);
}

void Lobby::on_host_report(Batch& out, const Reply<HostReport>& reply, const Pending& pending) {
    if (host_report_action(reply) == HostReportAction::kStop) {
        // 4.6 오류 표의 첫 행. 방을 세운 뒤면 end_room, 그 전이면 시도의 실패다 (fail 머리).
        fail(out, FailCode::kControlPlaneExchangeFailed, reason_of(reply.failure, http::Op::kHostReport));
        return;
    }
    if (reply.outcome != Outcome::kSuccess || !reply.value) {
        return;  // rate_limited 와 일시 오류. 다음 주기에 다시 부른다. departed 는 그대로 둔다 (4.6)
    }

    // 성공이면 그 요청에 실었던 departed 와 reject 를 뺀다. released 에 없어도 뺀다 (4.6).
    departed_.erase(std::remove_if(departed_.begin(), departed_.end(),
                                   [&](std::uint32_t id) { return contains(pending.departed, id); }),
                    departed_.end());
    rejected_.erase(std::remove_if(rejected_.begin(), rejected_.end(),
                                   [&](std::uint32_t id) { return contains(pending.reject, id); }),
                    rejected_.end());

    const std::vector<PeerView>& peers = reply.value->peers;
    const Millis t = now();
    last_peers_ = peers;
    std::vector<std::uint32_t> still_here;
    std::vector<std::uint32_t> listed;
    for (const PeerView& peer : peers) {
        listed.push_back(peer.peer_id);
        // 호스트 수립 시간의 기점. 처음 보인 때다 (architecture.md 9장 수립 시간).
        first_seen_.try_emplace(peer.peer_id, t);
        const bool announced = contains(announced_, peer.peer_id);
        if (announced) {
            still_here.push_back(peer.peer_id);
        } else if (is_punch_ready(peer)) {
            // 상대마다 첫 응답에서 한 줄 (8.4 의 8번).
            out.log(LogLevel::Info, "control.peers", control_peers_fields(peer));
            still_here.push_back(peer.peer_id);
        }
    }
    announced_ = std::move(still_here);

    // 수락은 confirmed 에 나오거나 ready 가 참으로 보일 때까지 남는다. 응답에서 사라진 상대는 수락 목록, 거절한 목록,
    // 승인 창에서 지운다. 같은 peer_id 는 다시 오지 않는다 (4.6 수락과 거절, 2.2).
    const auto settled = [&](std::uint32_t id) {
        const auto it = std::find_if(peers.begin(), peers.end(), [id](const PeerView& p) { return p.peer_id == id; });
        return it == peers.end() || it->ready || contains(reply.value->confirmed, id);
    };
    approved_.erase(std::remove_if(approved_.begin(), approved_.end(), settled), approved_.end());
    refused_.erase(std::remove_if(refused_.begin(), refused_.end(),
                                  [&](std::uint32_t id) { return !contains(listed, id); }),
                   refused_.end());
    // 응답에 없는 상대는 서버에 이미 없다. 거절을 보고할 것도 없다. 그래서 보고하지 못한 reject 는 늘 응답의 peers 안에
    // 있고 MAX_PEERS - 1 을 넘지 않는다.
    rejected_.erase(std::remove_if(rejected_.begin(), rejected_.end(),
                                   [&](std::uint32_t id) { return !contains(listed, id); }),
                    rejected_.end());
    const std::vector<std::string> names = armed_;
    for (const std::string& name : names) {
        const auto id = timer_peer(name, kApprovalTimerPrefix);
        if (id && !contains(listed, *id)) {
            disarm(out, name);
        }
    }
    // 새 참가 요청. 승인 창은 그 상대가 ready: false 로 처음 보인 때부터 센다 (protocol.md 11장 승인 창).
    for (const PeerView& peer : peers) {
        if (is_request(peer) && !armed(approval_timer(peer.peer_id))) {
            arm(out, approval_timer(peer.peer_id), kApprovalWindowMs);
            std::vector<LogField> fields;
            fields.push_back(field("peer_id", std::uint64_t{peer.peer_id}));
            fields.push_back(field("name", std::string_view(peer.name)));
            out.log(LogLevel::Info, "admission.request", std::move(fields));
            out.push(GuideLine{"  " + peer.name + " wants to join. Type approve " + peer.name + " or reject " +
                               peer.name + " within " + std::to_string(kApprovalWindowMs / 1000) + " s."});
        }
    }

    // 응답에도 없고 보고할 것도 남지 않은 상대는 잊는다. 같은 peer_id 는 다시 오지 않는다(2.2).
    for (auto it = pairs_.begin(); it != pairs_.end();) {
        if (!it->second.active && !contains(listed, it->first) && !contains(departed_, it->first)) {
            it = pairs_.erase(it);
        } else {
            ++it;
        }
    }
    for (auto it = first_seen_.begin(); it != first_seen_.end();) {
        if (!contains(listed, it->first) && pairs_.find(it->first) == pairs_.end()) {
            it = first_seen_.erase(it);
        } else {
            ++it;
        }
    }

    if (stage_ != LobbyStage::kSettled) {
        return;  // 방을 세우기 전에는 세션도 명부도 없다 (머리의 경계 표)
    }
    push_roster(out);
    for (const PeerView& peer : peers) {
        // 8.4 의 9번. 쌍은 그 방에서 한 번만 연다.
        if (is_punch_ready(peer) && pairs_.find(peer.peer_id) == pairs_.end()) {
            open_pair(out, peer, first_seen_[peer.peer_id]);
        }
    }
}

void Lobby::open_pair(Batch& out, const PeerView& peer, Millis setup_base_ms) {
    // same_lan 은 자기 STUN 이 성공했을 때만 값이 있다 (architecture.md 6.3).
    std::optional<bool> same_lan;
    if (stun_view_) {
        same_lan = std::any_of(peer.candidates.begin(), peer.candidates.end(), [this](const Candidate& c) {
            return c.kind == CandidateKind::kReflexive && c.endpoint.address() == stun_view_->public_ip;
        });
    }
    pairs_[peer.peer_id] = Pair{peer.name, true, same_lan};

    OpenSession open;
    open.request.local_peer_id = peer_id_;
    open.request.local_virtual_ip = local_vip_;
    open.request.peer_id = peer.peer_id;
    open.request.peer_virtual_ip = peer.virtual_ip;
    open.request.candidates = endpoints(peer.candidates);
    open.request.peer_is_host = role_ == LobbyRole::kPlayer;
    open.request.peer_name = peer.name;
    open.request.local_key = *key_;
    open.request.peer_public_key = peer.public_key;
    open.role = role_;
    open.setup_base_ms = setup_base_ms;
    open.facts = facts(same_lan);
    out.push(std::move(open));

    // protocol.md 10.2 의 6번. 음수면 즉시 시작한다.
    const std::int64_t delay = static_cast<std::int64_t>(peer.punch_delay_ms) - peer.elapsed_since_ready_ms;
    if (delay <= 0) {
        out.push(StartPunch{peer.peer_id});
    } else {
        arm(out, punch_timer(peer.peer_id), static_cast<Millis>(delay));
    }
}

void Lobby::close_pair(Batch& out, std::uint32_t peer_id, std::optional<FailCode> failure) {
    const auto it = pairs_.find(peer_id);
    if (it == pairs_.end() || !it->second.active) {
        return;
    }
    it->second.active = false;
    disarm(out, punch_timer(peer_id));
    if (failure) {
        print_fail(out, *failure, FailReason::kNone, it->second.name);
    }
    if (role_ == LobbyRole::kPlayer) {
        // 플레이어는 실패면 FAIL 뒤, CLOSED 면 그대로 로비로 간다 (concurrency.md 7장 로비).
        end_attempt(out, failure ? "failed" : "closed");
        return;
    }
    // 호스트는 방에 남는다. 끝난 피어를 알리고 바로 보고한다 (control_plane.md 4.6).
    if (!contains(departed_, peer_id) && departed_.size() < kMaxOthers) {
        departed_.push_back(peer_id);
    }
    if (reporting_) {
        send_host_report(out);
    }
    if (room_ended_ && active_pairs() == 0) {
        end_attempt(out, "room_ended");
    }
}

LobbyActions Lobby::on_session_event(const SessionEvent& event) {
    Batch out;
    if (event.to == peer::SessionState::kConnected) {
        if (const auto it = pairs_.find(event.peer_id); it != pairs_.end() && it->second.active) {
            out.push(GuideLine{"  Connected: " + (it->second.name.empty() ? std::string("peer") : it->second.name)});
        }
        return std::move(out).finish();
    }
    // 로비면 pairs_ 가 비어 close_pair 가 거른다 (end_attempt).
    if (!peer::is_terminal(event.to)) {
        return std::move(out).finish();
    }
    std::optional<FailCode> failure;
    if (event.to == peer::SessionState::kFailed) {
        failure = to_fail_code(event.failure.value_or(peer::SessionFailure::kTunnelDropped));
    }
    close_pair(out, event.peer_id, failure);
    return std::move(out).finish();
}

LobbyActions Lobby::on_session_open_failed(std::uint32_t peer_id) {
    Batch out;
    const auto it = pairs_.find(peer_id);
    if (it == pairs_.end() || !it->second.active) {
        return std::move(out).finish();
    }
    const FailCode code = FailCode::kControlPlaneExchangeFailed;
    {
        std::vector<LogField> fields;
        fields.push_back(field("peer_id", std::uint64_t{peer_id}));
        fields.push_back(field("code", to_token(code)));
        out.log(LogLevel::Error, "session.failed", std::move(fields));
    }
    out.push(RecordAttempt{role_, peer_id, to_token(code), facts(it->second.same_lan)});
    // CPEF 의 <상대> 는 `-` 다 (architecture.md 3.5). 그래서 이름을 넘기지 않게 이름을 지운다.
    it->second.name.clear();
    close_pair(out, peer_id, code);
    return std::move(out).finish();
}

LobbyActions Lobby::on_shutdown() {
    Batch out;
    if (in_lobby()) {
        return std::move(out).finish();
    }
    record_unfinished(out, "ABORTED");
    end_attempt(out, "shutdown", false);
    return std::move(out).finish();
}

LobbyActions Lobby::on_timer(std::string_view name) {
    Batch out;
    if (!owns_timer(name) || !armed(name)) {
        return std::move(out).finish();
    }
    forget_armed(name);

    if (name == kRetryTimer) {
        if (stage_ == LobbyStage::kIssuing || stage_ == LobbyStage::kRegistering) {
            send_or_defer_request(out);
        }
    } else if (name == kPollTimer) {
        // 앞 요청이 미결이면 그 바퀴는 건너뛴다 (concurrency.md 8장).
        if (stage_ == LobbyStage::kPolling && !pending_) {
            std::optional<std::string> body = get_peers_body(room_id_, peer_id_, *token_);
            if (!body) {
                fail(out, FailCode::kControlPlaneExchangeFailed);
            } else {
                submit(out, http::Op::kGetPeers, std::move(*body));
            }
        }
    } else if (name == kDeadlineTimer) {
        if (stage_ == LobbyStage::kPolling) {
            // 미결 get_peers 가 있어도 지금 끝낸다. 그 응답은 버린다 (concurrency.md 8장).
            fail(out, FailCode::kControlPlaneExchangeFailed, FailReason::kHostTimeout);
        }
    } else if (name == kHostReportTimer) {
        if (reporting_) {
            send_host_report(out);
        }
    } else if (const auto peer_id = timer_peer(name, kPunchTimerPrefix)) {
        // 10.2 의 6번. 그 쌍이 그 사이 끝났으면 close_pair 가 이 타이머를 지워 여기 오지 않는다.
        out.push(StartPunch{*peer_id});
    } else if (const auto request = timer_peer(name, kApprovalTimerPrefix)) {
        // 승인 창이 지나도록 답이 없으면 호스트가 거절한다 (control_plane.md 4.6). 답했거나 응답에서 사라졌으면 이
        // 타이머는 이미 지워졌다.
        const auto it = std::find_if(last_peers_.begin(), last_peers_.end(),
                                     [&](const PeerView& peer) { return peer.peer_id == *request; });
        if (it != last_peers_.end() && is_request(*it)) {
            out.push(GuideLine{"  " + it->name + " was not answered in time and was turned away."});
            refuse(out, *request, "timeout");
        }
    }
    return std::move(out).finish();
}

}  // namespace sangtachi::control
