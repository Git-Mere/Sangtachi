#include "sangtachi/client_process.hpp"

#include "sangtachi/args.hpp"
#include "sangtachi/console.hpp"
#include "sangtachi/control/channel.hpp"
#include "sangtachi/control/http.hpp"
#include "sangtachi/control/lobby.hpp"
#include "sangtachi/control/ops.hpp"
#include "sangtachi/control/runner.hpp"
#include "sangtachi/counters.hpp"
#include "sangtachi/log.hpp"
#include "sangtachi/loop.hpp"
#include "sangtachi/record.hpp"
#include "sangtachi/telemetry/telemetry.hpp"
#include "sangtachi/telemetry/uploader.hpp"
#include "sangtachi/network/stun_client.hpp"
#include "sangtachi/network/udp_socket.hpp"
#include "sangtachi/network/wsa.hpp"
#include "sangtachi/protocol_constants.hpp"
#include "sangtachi/platform/random.hpp"
#include "sangtachi/platform/record_file.hpp"
#include "sangtachi/platform/resolve.hpp"
#include "sangtachi/platform/tun.hpp"
#include "sangtachi/platform/wait.hpp"
#include "sangtachi/timer.hpp"
#include "sangtachi/tunnel/data_sender.hpp"
#include "sangtachi/tunnel/tunnel.hpp"

#ifdef SANGTACHI_TEST_BUILD
#include "sangtachi/testbuild/instrument.hpp"
#endif

#include <cstddef>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <iostream>
#include <memory>
#include <optional>
#include <span>
#include <string>
#include <string_view>
#include <utility>
#include <vector>

namespace {

using sangtachi::kStartupFailure;

// join 상한. `[telemetry]` 와 `[control]` 을 합쳐 2초다 (concurrency.md 7장 종료).
constexpr std::uint32_t kJoinCapMs = 2000;

// 텔레메트리 레코드의 프로세스 값 (architecture.md 6.3). instance_id 는 run_process 가 채운다.
sangtachi::telemetry::Stamp process_stamp() {
    sangtachi::telemetry::Stamp stamp;
#ifdef _WIN32
    stamp.os = "windows";
#else
    stamp.os = "linux";
#endif
#ifdef SANGTACHI_GUI_BUILD
    stamp.ui = "gui";
#else
    stamp.ui = "console";
#endif
#ifdef SANGTACHI_TEST_BUILD
    stamp.build_kind = "test";
#else
    stamp.build_kind = "release";
#endif
    return stamp;
}

// 로그 파일 이름. 기동 실패를 알릴 때 화면에 넘긴다. 열기 전이면 비어 있다.
std::string g_log_name;
// 로그의 받는 곳. 루프가 시작할 때 기동이 끝났다고 알린다. 열기 전이면 널이다.
sangtachi::FileLogSink* g_log_sink = nullptr;

sangtachi::Millis now_ms() noexcept {
    return static_cast<sangtachi::Millis>(sangtachi::platform::monotonic_ms());
}

// architecture.md 3.5 기동 입력. `--stun` 을 주지 않았으면 기본 목록을 쓴다.
//
// 돌려주는 것은 인자 문자열을 가리키는 뷰다. 부르는 쪽의 args 가 살아 있는 동안만 쓴다.
std::vector<sangtachi::network::StunServerName> stun_list(const sangtachi::Args& args) {
    std::vector<sangtachi::network::StunServerName> list;
    if (args.stun.empty()) {
        list.assign(sangtachi::network::kDefaultStunServers.begin(),
                    sangtachi::network::kDefaultStunServers.end());
        return list;
    }
    list.reserve(args.stun.size());
    for (const auto& entry : args.stun) {
        list.push_back(sangtachi::network::StunServerName{entry.host, entry.port});
    }
    return list;
}

// architecture.md 9장의 socket.error. op 는 실패한 호출 이름이다. 소켓 밖의 호출도
// 같은 줄로 낸다. 기동 실패를 읽는 쪽이 이벤트 키를 하나만 알면 되게 하려는 것이다.
void emit_op_error(std::string_view op, std::uint64_t code) {
    const sangtachi::LogField fields[] = {
        sangtachi::field("op", op),
        sangtachi::field("code", code),
    };
    sangtachi::emit(sangtachi::LogLevel::Error, "socket.error", fields);
}

void emit_socket_error(std::string_view op, int code) {
    emit_op_error(op, static_cast<std::uint64_t>(code));
}

// architecture.md 7장 어댑터 수명의 기동 단계. 0 이면 tun 에 어댑터가 들었다. 그 밖의 값은 기동
// 실패의 종료 코드다. 실패마다 `adapter.error` 줄 하나를 낸다.
int open_adapter(std::unique_ptr<sangtachi::platform::TunDevice>& tun, sangtachi::ClientUi& ui) {
    using sangtachi::LogLevel;
    using sangtachi::field;
    // 실행 파일 옆의 파일 셋을 먼저 본다 (architecture.md 7장 어댑터 수명). 없으면 뒤 단계가 이유를 알 수 없는 실패로
    // 끝난다. 스크립트가 없으면 PowerShell 이 종료 코드만 남긴다.
    if (const auto missing = sangtachi::platform::missing_adapter_files(); !missing.empty()) {
        std::string names;
        for (const auto name : missing) {
            names += names.empty() ? "" : ",";
            names += name;
        }
        const sangtachi::LogField fields[] = {
            field("reason", std::string_view("missing_file")),
            field("file", std::string_view(names)),
        };
        sangtachi::emit(LogLevel::Error, "adapter.error", fields);
        ui.adapter_files_missing();
        return kStartupFailure;
    }
    if (!sangtachi::platform::is_elevated()) {
        // windows-prereq.md 1절. 어댑터를 만들다 실패하는 것보다 시작 전에 막는다.
        const sangtachi::LogField fields[] = {field("reason", std::string_view("not_elevated"))};
        sangtachi::emit(LogLevel::Error, "adapter.error", fields);
        return kStartupFailure;
    }

    // windows-prereq.md 7절. 판정은 스크립트의 종료 코드다. unknown 은 통과가 아니다.
    const auto subnet = sangtachi::platform::run_subnet_check(sangtachi::adapter::kSubnetText);
    if (subnet.verdict != sangtachi::platform::SubnetVerdict::kProceed) {
        std::string blocks;
        for (const auto& prefix : subnet.blocks) {
            blocks += blocks.empty() ? "" : ",";
            blocks += prefix;
        }
        const std::string_view verdict =
            subnet.verdict == sangtachi::platform::SubnetVerdict::kBlock ? "block" : "unknown";
        const sangtachi::LogField fields[] = {
            field("reason", std::string_view("subnet")),
            field("verdict", verdict),
            field("exit_code", static_cast<std::uint64_t>(subnet.exit_code)),
            field("overlaps", blocks.empty() ? std::string_view("-") : std::string_view(blocks)),
            field("op", subnet.failure.op.empty() ? std::string_view("-") : subnet.failure.op),
            field("code", static_cast<std::uint64_t>(subnet.failure.code)),
        };
        sangtachi::emit(LogLevel::Error, "adapter.error", fields);
        return kStartupFailure;
    }

    auto opened = sangtachi::platform::TunDevice::open(sangtachi::protocol::kAdapterMtu);
    if (!opened.device) {
        const sangtachi::LogField fields[] = {
            field("reason", std::string_view("open")),
            field("op", opened.failure.op),
            field("code", static_cast<std::uint64_t>(opened.failure.code)),
        };
        sangtachi::emit(LogLevel::Error, "adapter.error", fields);
        return kStartupFailure;
    }
    tun = std::move(opened.device);
    const sangtachi::LogField fields[] = {
        field("name", sangtachi::adapter::kName),
        field("guid", sangtachi::platform::interface_id_text(tun->guid())),
        field("luid", tun->luid()),
        field("mtu", static_cast<std::uint64_t>(sangtachi::protocol::kAdapterMtu)),
    };
    sangtachi::emit(LogLevel::Info, "adapter.open", fields);

    // windows-prereq.md 2절 클라이언트가 만드는 규칙. 어댑터가 선 뒤에 부른다. 규칙이 그 어댑터에 묶여야
    // 하기 때문이다. 판정은 스크립트의 종료 코드이고 unknown 은 통과가 아니다. 어긋나면 어댑터를 닫고
    // 끝난다(부르는 쪽이 tun 을 버린다).
    const auto firewall = sangtachi::platform::run_firewall_check();
    if (firewall.verdict == sangtachi::platform::FirewallVerdict::kSkipped) {
        // Linux 는 방화벽을 만지지 않는다. 호스트의 인바운드는 사람이 연다 (linux-prereq.md 5절).
        const sangtachi::LogField skipped_fields[] = {field("verdict", std::string_view("skipped"))};
        sangtachi::emit(LogLevel::Info, "adapter.firewall", skipped_fields);
        return 0;
    }
    const auto joined = [](const std::vector<std::string>& items) {
        std::string out;
        for (const auto& item : items) {
            out += out.empty() ? "" : ",";
            out += item;
        }
        return out.empty() ? std::string("-") : out;
    };
    const std::string failed = joined(firewall.failed);
    const std::string unknown = joined(firewall.unknown);
    if (firewall.verdict != sangtachi::platform::FirewallVerdict::kPass) {
        const std::string_view verdict =
            firewall.verdict == sangtachi::platform::FirewallVerdict::kFail ? "fail" : "unknown";
        // 규칙은 그 이름으로 지운다(`Remove-NetFirewallRule -DisplayName '<이름>'`). 로그 값에는 공백을
        // 싣지 않으므로 명령이 아니라 이름을 싣는다 (architecture.md 9장).
        const sangtachi::LogField error_fields[] = {
            field("reason", std::string_view("firewall")),
            field("verdict", verdict),
            field("exit_code", static_cast<std::uint64_t>(firewall.exit_code)),
            field("failed", failed),
            field("unknown", unknown),
            field("op", firewall.failure.op.empty() ? std::string_view("-") : firewall.failure.op),
            field("code", static_cast<std::uint64_t>(firewall.failure.code)),
        };
        sangtachi::emit(LogLevel::Error, "adapter.error", error_fields);
        return kStartupFailure;
    }
    const sangtachi::LogField firewall_fields[] = {
        field("verdict", std::string_view("pass")),
        field("created", joined(firewall.created)),
    };
    sangtachi::emit(LogLevel::Info, "adapter.firewall", firewall_fields);
    return 0;
}

// 화면 큐의 항목 (concurrency.md 6장). 루프가 아는 것으로 채운다. 단계는 루프가 도는 kReady 다.
sangtachi::ui::ScreenState screen_state(const sangtachi::control::Lobby& lobby,
                                        sangtachi::tunnel::Tunnel& tunnel) {
    using sangtachi::control::LobbyRole;
    sangtachi::ui::ScreenState s;
    s.phase = sangtachi::ui::Phase::kReady;
    s.in_lobby = lobby.in_lobby();
    s.role = lobby.role();
    s.request_pending = lobby.request_pending();
    s.awaiting_host = lobby.awaiting_host();
    s.name.assign(lobby.name());
    s.room_id.assign(lobby.room_id());
    s.own_virtual_ip = lobby.virtual_ip();
    s.own_peer_id = lobby.peer_id();
    // 멤버 목록의 출처는 명부다 (architecture.md 3.5 멤버 목록). 호스트는 자기가 보내는 명부, 플레이어는 호스트와의
    // 세션이 받아들인 마지막 명부다. 로비에서는 역할이 없으므로 비었다.
    const sangtachi::tunnel::Roster* roster = nullptr;
    if (lobby.role() == LobbyRole::kHost && tunnel.roster().current()) {
        roster = &*tunnel.roster().current();
    } else if (lobby.role() == LobbyRole::kPlayer && lobby.host_peer()) {
        const sangtachi::peer::Session* host = tunnel.find(*lobby.host_peer());
        if (host != nullptr && host->last_roster()) {
            roster = &*host->last_roster();
        }
    }
    sangtachi::ui::set_members(s, roster);
    if (lobby.role() == LobbyRole::kHost) {
        s.room_open = lobby.host_reporting();
        s.locked = lobby.locked();
        sangtachi::ui::set_requests(s, lobby.join_requests());
    }
    s.fail_seq = lobby.fail_count();
    s.fail_code = lobby.last_fail().code;
    s.fail_reason = lobby.last_fail().reason;
    s.fail_peer.assign(lobby.last_fail().peer);
    return s;
}

// 이벤트 하나를 들고 스코프 끝에서 닫는다.
class OwnedEvent {
public:
    explicit OwnedEvent(sangtachi::platform::WaitHandle handle) noexcept : handle_(handle) {}
    ~OwnedEvent() { sangtachi::platform::close_event(handle_); }
    OwnedEvent(const OwnedEvent&) = delete;
    OwnedEvent& operator=(const OwnedEvent&) = delete;
    OwnedEvent(OwnedEvent&&) = delete;
    OwnedEvent& operator=(OwnedEvent&&) = delete;

    [[nodiscard]] sangtachi::platform::WaitHandle get() const noexcept { return handle_; }

private:
    sangtachi::platform::WaitHandle handle_;
};

// 기동의 나머지와 루프. 제어 서버 주소를 해석한 뒤에 부른다 (control_plane.md 8.4 의 3번부터).
//
// 0 이면 루프가 종료로 끝났다. 그 밖의 값은 기동 실패의 종료 코드다.
int run_client(const sangtachi::Args& args, sangtachi::Counters& counters,
               sangtachi::platform::WaitHandle shutdown_event,
               sangtachi::control::ControlChannel& control,
               sangtachi::record::RecordWriter& records,
               sangtachi::platform::TunDevice* tun, sangtachi::ClientUi& ui,
               sangtachi::telemetry::Uploader* uploader, const sangtachi::telemetry::Stamp& stamp) {
    // **이름 해석은 `[loop]` 시작 전에 목록 전체를 한 번 한다** (architecture.md 3.5
    // 기동 입력). getaddrinfo 는 동기 호출이라 `[loop]` 안에 두면 응답이 올 때까지 한
    // 바퀴가 멈춘다. 해석 실패와 중복 엔드포인트를 거르는 규칙은 그 절에 있고
    // 판정은 network/stun_client.hpp 의 resolve_stun_servers 가 한다.
    const auto stun_names = stun_list(args);
    auto stun_servers = sangtachi::network::resolve_stun_servers(
        stun_names, [](std::string_view host, std::uint16_t port) {
            return sangtachi::platform::resolve_ipv4(host, port);
        });

    auto opened = sangtachi::network::open_udp_socket();
    if (!opened.ok()) {
        emit_socket_error(opened.failed_op, opened.error);
        return kStartupFailure;
    }

    // architecture.md 9장의 socket.bind. spec.md M-1 기동 판정이 이 줄을 읽는다.
    {
        const sangtachi::LogField fields[] = {
            sangtachi::field("local", opened.socket->local().to_string()),
            sangtachi::field("rcvbuf_requested",
                           static_cast<std::uint64_t>(opened.socket->rcvbuf_requested())),
            sangtachi::field("rcvbuf_applied",
                           static_cast<std::uint64_t>(opened.socket->rcvbuf_applied())),
        };
        sangtachi::emit(sangtachi::LogLevel::Info, "socket.bind", fields);
    }

    // 로컬 후보의 포트다. 6장 getsockname 의 값 하나를 모든 로컬 후보에 쓴다 (protocol.md 10.1).
    const std::uint16_t local_port = opened.socket->local().port();

    sangtachi::LoopOptions options;
    options.shutdown_event = shutdown_event;
#ifdef SANGTACHI_TEST_BUILD
    options.probe_timer = true;
    {
        const sangtachi::LogField fields[] = {
            sangtachi::field("build", std::string_view("test")),
        };
        sangtachi::emit(sangtachi::LogLevel::Warn, "build.test", fields);
    }
#endif

    auto session = sangtachi::ConsoleSession::create();
    if (!session) {
        emit_socket_error("CreateEvent", 0);
        return kStartupFailure;
    }

    sangtachi::EventLoop loop(std::move(*opened.socket), counters, session->queue(),
                            session->event(), options);
    if (!loop.valid()) {
        emit_socket_error("CreateEvent", 0);
        return kStartupFailure;
    }

    // 제어 응답 이벤트가 대기 집합의 순위 4 로 들어온다 (concurrency.md 2장 대기).
    loop.attach_control(&control);
    if (!loop.valid()) {
        emit_socket_error("CreateEvent", 0);
        return kStartupFailure;
    }

    // 어댑터의 읽기 이벤트가 순위 2 로 들어온다 (concurrency.md 2장 대기). `--no-adapter` 면 없다.
    if (tun != nullptr) {
        loop.attach_adapter(tun);
        if (!loop.valid()) {
            emit_op_error("WintunGetReadWaitEvent", 0);
            return kStartupFailure;
        }
    }

    const auto& server = *args.server;

    // 3.3 의 Host 헤더 값. `--server` 의 이름 또는 IPv4 와 포트다 (control_plane.md 3.3).
    // 인자 검사를 지난 값이라 거부되지 않는다. 거부되면 요청을 하나도 만들 수 없으므로
    // 기동 실패로 다룬다.
    auto host_header = sangtachi::control::http::host_header(server.host, server.port);
    if (!host_header) {
        const sangtachi::LogField fields[] = {
            sangtachi::field("reason", std::string_view("bad_host_header")),
        };
        sangtachi::emit(sangtachi::LogLevel::Error, "control.server", fields);
        return kStartupFailure;
    }

    // 8장 수신 검증 파이프라인과 세션 표 (tunnel/tunnel.hpp). 세션은 로비가 랑데부(10.2)에서 연다.
    // 실행기보다 먼저 만든다. 실행기가 이것을 가리킨다.
    //
    // 8.4 를 통과한 DATA 가 갈 곳 (concurrency.md 3장의 표). 어댑터가 있으면 두 빌드 모두 주입한다.
    // 어댑터가 없으면 제품 빌드는 훅을 비워 drop_no_sink 이고, 시험 빌드는 그 칸에 `data.rx` 와 에코
    // 응답기를 붙인다 (ADR 0023).
    // 제품 빌드는 훅이 없어 읽는 곳이 없다. g++ 의 unused-but-set 경고를 막는다.
    [[maybe_unused]] sangtachi::tunnel::DataSender* sender_slot = nullptr;  // 훅이 에코를 넘길 곳. 아래에서 채운다
    sangtachi::tunnel::TunnelDeps tunnel_deps;
    if (tun != nullptr) {
        // 실패는 inject_packet 이 센다. 재시도하지 않는다 (concurrency.md 3장 주입 실패).
        tunnel_deps.data_sink = [&loop](std::span<const std::byte> inner) { (void)loop.inject_packet(inner); };
    } else {
#ifdef SANGTACHI_TEST_BUILD
        tunnel_deps.data_sink = [&sender_slot](std::span<const std::byte> inner) {
            sangtachi::testbuild::emit_data_rx(inner);
            sangtachi::testbuild::emit_echo_rtt(inner, sangtachi::platform::monotonic_us() / 1000);
            // 수신 처리 중에 다시 보내지 않는다. 큐에 넣고 루프의 송신 몫에서 보낸다.
            if (auto reply = sangtachi::testbuild::make_echo_reply(inner); reply && sender_slot) {
                sender_slot->enqueue(std::move(*reply));
            }
        };
#endif
    }
    tunnel_deps.send = [&loop](const sangtachi::network::Endpoint& to,
                               std::span<const std::byte> payload) {
        // tx_err_send 는 세션이 자기 표에 센다 (counters.hpp 의 두 범위).
        return loop.send_datagram_uncounted(to, payload);
    };
    tunnel_deps.clock = [] { return now_ms(); };
    tunnel_deps.rtt_clock_us = [] { return sangtachi::platform::monotonic_us(); };
    sangtachi::tunnel::Tunnel tunnel(counters, std::move(tunnel_deps));
#ifdef SANGTACHI_TEST_BUILD
    tunnel.set_tx_observer(
        [](std::span<const std::byte> inner) { sangtachi::testbuild::emit_data_tx(inner); });
#endif

    // 어댑터에서 읽은 패킷 (concurrency.md 3장 drain_wintun 의 route_and_send). 8.5 를 거쳐 DATA 로
    // 나간다. 시험 빌드는 라우팅 범위 밖으로 가는 ICMP 에코 요청에 먼저 답하고, 답한 것은 라우팅으로
    // 보내지 않는다 (roadmap.md Phase 6 검증).
    if (tun != nullptr) {
        loop.set_adapter_handler([&loop, &tunnel](std::span<const std::byte> packet) {
#ifdef SANGTACHI_TEST_BUILD
            if (auto reply = sangtachi::testbuild::make_icmp_echo_reply(packet)) {
                (void)loop.inject_packet(*reply);
                return;
            }
#else
            (void)loop;
#endif
            (void)tunnel.send_data(packet);
        });
    }

    // 로비와 그 행동 실행기 (control/runner.hpp). STUN 은 시도마다 새로 돈다
    // (control_plane.md 8.4: 2번 DNS 와 3번 bind 만 프로세스에 한 번이다). 그래서 기동 시
    // 여기서 STUN 을 돌리지 않는다. 해석한 서버 목록만 넘긴다.
    sangtachi::control::RunnerDeps deps;
    deps.host_header = std::move(*host_header);
    deps.stun_servers = std::move(stun_servers);
    deps.nonce = [] { return sangtachi::control::generate_client_nonce(); };
    deps.retry_delay = [] { return sangtachi::control::random_retry_ms(); };
    // 처음 표시 이름 (architecture.md 3.5). --name 이거나 run_process 가 만든 기본 이름이다.
    deps.name = *args.name;
    deps.submit = [&control](sangtachi::control::ControlRequest request) {
        return control.submit(std::move(request));
    };
    deps.send = [&loop](const sangtachi::network::Endpoint& to,
                        std::span<const std::byte> payload) {
        // STUN 은 루프의 소켓으로 보낸다 (protocol.md 6장 소켓 소유권).
        return loop.send_datagram(to, payload);
    };
    deps.print = [&ui](std::string_view line) { ui.print_line(line); };
    deps.print_guide = [&ui](std::string_view line) { ui.guide_line(line); };
    deps.print_redirected = [&ui](std::string_view line) { ui.redirected_line(line); };
    deps.clock = [] { return now_ms(); };
    // 받은 후보 위생의 자기 서브넷 행 (protocol.md 10.1). 집합은 루프가 소유한다 (concurrency.md 5장).
    deps.own_subnets = [&loop]() -> const sangtachi::peer::OwnSubnets& { return loop.own_subnets(); };
    // 로컬 후보 수집 (protocol.md 10.1). register_candidate 직전에 한 번 모으고 자기 서브넷 집합을 바꾼다.
    deps.candidate_sources = sangtachi::peer::platform_candidate_sources();
    deps.local_port = local_port;
    deps.set_own_subnets = [&loop](sangtachi::peer::OwnSubnets subnets) {
        loop.set_own_subnets(std::move(subnets));
    };
    deps.tunnel = &tunnel;
    // 가상 어댑터의 주소 (architecture.md 7장 어댑터 수명). 붙이지 못하면 종료한다.
    if (tun != nullptr) {
        deps.own_wintun = tun->guid();
        deps.assign_address = [tun, &loop](std::uint32_t virtual_ip) {
            const auto assigned = tun->assign_address(virtual_ip);
            if (!assigned.ok) {
                const sangtachi::LogField fields[] = {
                    sangtachi::field("reason", std::string_view("address")),
                    sangtachi::field("stage", assigned.reason),
                    sangtachi::field("op", assigned.failure.op.empty() ? std::string_view("-")
                                                                      : assigned.failure.op),
                    sangtachi::field("code", static_cast<std::uint64_t>(assigned.failure.code)),
                };
                sangtachi::emit(sangtachi::LogLevel::Error, "adapter.error", fields);
                loop.request_shutdown();
                return;
            }
            const sangtachi::LogField fields[] = {
                sangtachi::field("virtual_ip", sangtachi::network::format_ipv4(virtual_ip)),
                sangtachi::field("route", assigned.route_created ? std::string_view("created")
                                                                 : std::string_view("on_link")),
            };
            sangtachi::emit(sangtachi::LogLevel::Info, "adapter.address", fields);
        };
        deps.clear_address = [tun] {
            if (const auto failed = tun->clear_address(); !failed.op.empty()) {
                const sangtachi::LogField fields[] = {
                    sangtachi::field("reason", std::string_view("clear_address")),
                    sangtachi::field("op", failed.op),
                    sangtachi::field("code", static_cast<std::uint64_t>(failed.code)),
                };
                sangtachi::emit(sangtachi::LogLevel::Warn, "adapter.error", fields);
            }
        };
    }
    // 로컬 기록 파일 (architecture.md 9장). 줄은 실행기가 정하고 이 파일이 쓴다.
    deps.records.establish = [&records](std::string_view role, std::optional<std::uint32_t> peer,
                                        std::string_view result, std::optional<std::uint64_t> rtt_us,
                                        std::optional<std::uint64_t> setup_ms) {
        return records.establish(role, peer, result, rtt_us, setup_ms);
    };
    deps.records.end = [&records](std::uint64_t attempt, std::string_view role,
                                  std::optional<std::uint32_t> peer, std::string_view result,
                                  std::optional<std::uint64_t> rtt_us) {
        records.end(attempt, role, peer, result, rtt_us);
    };
    // 텔레메트리 레코드 (architecture.md 9장 텔레메트리 업로드). 껐으면 비워 둔다. 큐가 차면 uploader 가 세고 버린다.
    if (uploader != nullptr) {
        deps.telemetry = [uploader, &stamp](const sangtachi::telemetry::Record& record) {
            (void)uploader->push(sangtachi::telemetry::QueuedRecord{record.kind, sangtachi::telemetry::to_json(record, stamp)});
        };
        loop.set_counter_sync([uploader, &counters] {
            counters.set(sangtachi::Counter::TelemetryUploadFailed, uploader->upload_failed());
        });
    }
    sangtachi::control::ControlRunner runner(std::move(deps), loop.timers(), counters);

    // 세션의 전이는 실행기가 베껴 두고, 터널 호출이 끝난 뒤 flush 가 처리한다 (control/runner.hpp).
    tunnel.set_transition_handler([&runner](const sangtachi::peer::Session& session,
                                            sangtachi::peer::SessionState from,
                                            sangtachi::peer::SessionState to) {
        runner.on_session_transition(session, from, to);
    });

    loop.set_lobby_command_handler([&runner](const sangtachi::control::LobbyCommand& command) {
        runner.on_command(command);
    });
    loop.set_control_handler([&runner](sangtachi::control::ControlResponse response) {
        runner.on_response(response);
    });
    loop.set_stun_handler([&runner](const sangtachi::network::Endpoint& from,
                                    std::span<const std::byte> payload) {
        runner.on_stun_datagram(from, payload);
    });
    loop.set_tick_handler([&runner](const sangtachi::TimerTick& tick) {
        runner.on_timer(tick.name);
    });

    loop.set_tunnel_handler([&tunnel, &runner](const sangtachi::network::Endpoint& from,
                                               std::span<const std::byte> payload) {
        tunnel.on_datagram(from, payload);
        runner.flush();
    });
    // 바퀴의 끝에서 창에 보일 상태를 넘긴다 (concurrency.md 6장 화면 큐). 화면 큐에 넣지 못한 항목이 남으면
    // kGuiPollMs 뒤에 한 바퀴 더 돈다. 그 마감이 없으면 로비에서는 다음 사건까지 루프가 깨지 않는다.
    std::optional<sangtachi::Millis> screen_retry;
    loop.set_deadline_source(sangtachi::EventLoop::DeadlineSource{
        [&tunnel, &screen_retry] {
            std::optional<sangtachi::Millis> earliest = tunnel.earliest_deadline();
            if (screen_retry && (!earliest || *screen_retry < *earliest)) {
                earliest = screen_retry;
            }
            return earliest;
        },
        [&tunnel, &runner, &ui, &screen_retry](sangtachi::Millis now) {
            tunnel.run_timers(now);
            runner.flush();
            screen_retry = ui.screen(screen_state(runner.lobby(), tunnel))
                               ? std::optional<sangtachi::Millis>(now + sangtachi::ui::kGuiPollMs)
                               : std::nullopt;
        },
    });
    // 콘솔 `counters`: 프로세스 표 뒤에 남아 있는 세션마다 그 세션의 표 (architecture.md 9장).
    loop.set_counter_dump_handler([&tunnel] { tunnel.emit_session_counters(); });

    // 콘솔 `send` (roadmap.md Phase 4). 바퀴마다 kMaxDrain 개씩 나눠 보낸다.
    // 합성 패킷의 송신 시각(오프셋 32)은 RTT 기준선이 쓴다. RTT 시계로 채운다(concurrency.md 4장). 타이머
    // 시계(GetTickCount64)는 해상도가 약 15ms 라 같은 기기의 에코가 0 이나 15 로만 잰다.
    const auto rtt_ms = [] { return static_cast<sangtachi::Millis>(sangtachi::platform::monotonic_us() / 1000); };
    sangtachi::tunnel::DataSender sender(tunnel, rtt_ms);
    sender_slot = &sender;
    loop.set_send_handler([&sender](std::string_view rest) { sender.on_command(rest); });
    loop.set_work_source([&sender](std::size_t budget) { return sender.pump(budget); });

    loop.set_unknown_command_handler(
        [&ui] { ui.guide_line(sangtachi::control::kUnknownCommandGuide); });
    loop.set_console_line_hooks([&ui] { ui.command_begin(); }, [&ui] { ui.command_end(); });

    // CLI 역할은 기동 직후의 로비 명령이다 (architecture.md 3.5). 역할이 없으면 아무
    // 요청도 STUN 도 나가지 않고 로비 안내를 낸 뒤 기다린다.
    if (const auto command =
            sangtachi::control::startup_command(args.role, args.room)) {
        runner.on_command(*command);
    } else {
        runner.start();
    }
    ui.ready(session);
    // 첫 상태는 루프에 들어가기 전에 넘긴다. 로비에는 타이머가 없어 첫 바퀴가 다음 사건까지 오지 않는다.
    screen_retry = ui.screen(screen_state(runner.lobby(), tunnel))
                       ? std::optional<sangtachi::Millis>(now_ms() + sangtachi::ui::kGuiPollMs)
                       : std::nullopt;

    // 기동이 끝났다. 콘솔 창에는 이제 안내와 ROOM, FAIL 줄만 나온다 (architecture.md 9장 로그 출력).
    if (g_log_sink != nullptr) {
        g_log_sink->end_startup();
    }
    loop.run();
    session->request_stop();
    ui.closing();

    // concurrency.md 7장 종료의 (2)와 (3). 세션 없이 진행 중이던 시도의 기록 줄을 먼저 쓰고 시도를
    // 끝낸다(요청을 더 내지 않는다). 그 뒤 5.6 이 정한 대상 세션마다 CLOSE 1회를 보내고, 그 전이가
    // 세션의 기록 줄을 쓴다.
    runner.shutdown();
    tunnel.close_all(now_ms());
    runner.flush();
    // 같은 장의 (4) 가운데 세션 표 몫. 프로세스 표는 run_process 가 run_client 뒤에 낸다. 세션 표는
    // 터널과 함께 이 함수 끝에서 사라지므로 여기서 낸다.
    tunnel.emit_session_counters();

    // 루프가 든 핸들러를 먼저 끊는다. `runner` 는 `loop` 뒤에 선언되어 **먼저** 소멸하는데,
    // 그 핸들러들은 `runner` 를 참조로 붙든다.
    loop.set_lobby_command_handler(nullptr);
    loop.set_stun_handler(nullptr);
    loop.set_tick_handler(nullptr);
    loop.set_control_handler(nullptr);
    loop.set_tunnel_handler(nullptr);
    loop.set_deadline_source({});
    loop.set_counter_dump_handler(nullptr);
    loop.set_counter_sync(nullptr);
    loop.set_unknown_command_handler(nullptr);
    loop.set_console_line_hooks(nullptr, nullptr);
    loop.set_send_handler(nullptr);
    loop.set_work_source(nullptr);
    loop.set_adapter_handler(nullptr);
    tunnel.set_transition_handler(nullptr);
    return 0;
}


// 인자 검사 뒤의 전부. 0 이면 종료 절차로 끝났다. 그 밖의 값은 기동 실패의 종료 코드다.
int run_process_body(sangtachi::Args args, sangtachi::ClientUi& ui,
                     sangtachi::platform::WaitHandle supplied_shutdown, sangtachi::Counters& counters,
                     std::unique_ptr<sangtachi::telemetry::Uploader>& uploader) {

    // 로컬 기록 파일 (architecture.md 9장). 인자 검사 뒤, `[loop]` 를 시작하기 전에 연다. 열지 못하면
    // 기동 실패다. 기록 없이 돈 실행은 M-6 으로 판정할 수 없다. 로그에는 파일 이름만 싣는다.
    const std::string record_name = sangtachi::record::file_name(
        sangtachi::platform::wall_clock_unix_ms(), sangtachi::platform::current_process_id());
    auto record_file = sangtachi::platform::open_record_file(record_name);
    if (!record_file.ok()) {
        emit_op_error(record_file.failed_op, record_file.error);
        return kStartupFailure;
    }

    // 로그 파일 (architecture.md 9장 로그 출력). 기록 파일과 같은 이름으로 실행 파일 옆 logs\ 에 연다. 열지
    // 못하면 기동 실패다. 이 줄 앞의 로그는 표준 오류로만 나간다. 받는 곳과 파일은 프로세스 수명이다. 해제하지
    // 않는다. `[console]` 처럼 join 하지 않는 스레드가 main 뒤에도 emit 할 수 있다.
    {
        auto log_file = sangtachi::platform::open_log_file(record_name);
        if (!log_file.ok()) {
            emit_op_error(log_file.failed_op, log_file.error);
            return kStartupFailure;
        }
        auto* file = new sangtachi::platform::RecordFile(std::move(log_file.file));
        g_log_sink = new sangtachi::FileLogSink(
            [file](std::string_view line) { (void)file->write(line); }, ui.log_screen(),
            ui.log_screen_all());
        (void)sangtachi::set_log_sink(g_log_sink);
        g_log_name = record_name;
    }
    ui.loading();

    // `--name` 이 없으면 기본 이름을 만든다 (architecture.md 3.5). 난수원이 실패하면 기동 실패다.
    // 예측 가능한 값으로 대신하면 같은 방의 두 프로세스가 같은 이름을 받는다.
    if (!args.name) {
        args.name = sangtachi::make_default_name(
            [](std::span<std::byte> out) { return sangtachi::platform::random_bytes(out); });
        if (!args.name) {
            emit_op_error("random_bytes", 0);
            return kStartupFailure;
        }
        const sangtachi::LogField fields[] = {sangtachi::field("name", std::string_view(*args.name))};
        sangtachi::emit(sangtachi::LogLevel::Info, "lobby.name", fields);
    }

    // 텔레메트리 (architecture.md 3.5, 6.3). 켰으면 instance_id 를 한 번 만든다. 난수원이 실패하면 기동 실패다.
    // 껐으면 `[telemetry]` 를 띄우지 않고 한 줄을 남긴다.
    sangtachi::telemetry::Stamp stamp = process_stamp();
    if (args.telemetry) {
        auto instance_id = sangtachi::telemetry::make_instance_id(
            [](std::span<std::byte> out) { return sangtachi::platform::random_bytes(out); });
        if (!instance_id) {
            emit_op_error("random_bytes", 0);
            return kStartupFailure;
        }
        stamp.instance_id = std::move(*instance_id);
    } else {
        sangtachi::emit(sangtachi::LogLevel::Info, "telemetry.off", {});
    }

    {
        const sangtachi::LogField fields[] = {
            sangtachi::field("file", record_name),
        };
        sangtachi::emit(sangtachi::LogLevel::Info, "record.open", fields);
    }
    sangtachi::record::RecordWriter records(
        [&file = record_file.file](std::string_view bytes) { return file.write(bytes); },
        [] { return sangtachi::platform::wall_clock_unix_ms(); }, counters);

    // `[control]` 의 채널. **try 블록 밖에 둔다.** concurrency.md 7장 종료가 join(8) 을 정리
    // 완료(7) 뒤에 두고, 정리 완료는 try 블록이 닫힌 뒤에 신호하기 때문이다(아래). 블록 안에
    // 두면 블록이 닫힐 때 소멸자가 join 해 순서가 뒤집힌다. 채널은 Winsock 참조를 따로 들므로
    // 블록 안의 WsaContext 가 먼저 사라져도 `[control]` 의 소켓은 살아 있다
    // (control/channel.hpp).
    std::unique_ptr<sangtachi::control::ControlChannel> control;

    // **`--stun` 목록이 한 개면 기동 시 WARN 한 줄을 남긴다** (architecture.md 3.5 기동
    // 입력). 그 목록으로는 서로 다른 두 서버의 응답을 얻을 수 없어 5초를 기다린 뒤
    // STUN_DISCOVERY_FAILED 로 끝난다. 기다리기 전에 알린다.
    if (args.stun.size() == 1) {
        const sangtachi::LogField fields[] = {
            sangtachi::field("reason", std::string_view("single_server")),
        };
        sangtachi::emit(sangtachi::LogLevel::Warn, "stun.config", fields);
    }

    try {
        const sangtachi::network::WsaContext wsa;
        {
            const sangtachi::LogField fields[] = {
                sangtachi::field("version", wsa.negotiated_version()),
            };
            sangtachi::emit(sangtachi::LogLevel::Info, "wsa.init", fields);
        }

        // 종료 이벤트. 수동 리셋이다. **루프보다 먼저 만든다.** 제어 서버 주소의 해석이 UDP
        // bind 보다 앞이고(control_plane.md 8.4 의 2번과 3번), 그 사이의 Ctrl+C 도 종료 절차를
        // 타야 한다. 콘솔 제어 핸들러, `[control]`, 루프가 각자 복제해서 든다. 이 핸들은 try
        // 블록이 닫힐 때 닫는다.
        //
        // 부르는 쪽이 만든 것을 받았으면(GUI 빌드) 그것을 복제해 든다. 원본은 부르는 쪽이 닫는다.
        const OwnedEvent shutdown_event(
            supplied_shutdown != nullptr
                ? sangtachi::platform::duplicate_event(supplied_shutdown)
                : sangtachi::platform::create_event(sangtachi::platform::ResetMode::Manual));
        if (shutdown_event.get() == nullptr) {
            emit_socket_error(supplied_shutdown != nullptr ? "DuplicateHandle" : "CreateEvent", 0);
            return kStartupFailure;
        }

        // Ctrl+C 와 창 닫기에서도 종료 절차가 돌아야 한다 (concurrency.md 7장 종료).
        // 핸들러는 `[loop]` 소유 상태를 건드리지 않고 이벤트 핸들 둘만 만진다.
        const auto installed = ui.install_shutdown_source(shutdown_event.get());
        if (!installed.ok) {
            // 설치에 실패하면 창 닫기가 정리 없이 프로세스를 끝낸다. 그 상태로 기동하면
            // 종료 계약을 지키지 못하므로 기동 실패로 다룬다.
            emit_op_error(installed.failed_op, installed.error);
            return kStartupFailure;
        }

        // `[telemetry]` 를 띄운다 (concurrency.md 6장 텔레메트리 격리). 서비스 주소는 레코드마다 그 스레드가 해석한다.
        if (args.telemetry) {
            uploader = sangtachi::telemetry::Uploader::start(args.telemetry->host, args.telemetry->port,
                                                            *args.server_pin, shutdown_event.get(), counters);
            if (!uploader) {
                emit_op_error("TelemetryUploader.start", 0);
                return kStartupFailure;
            }
        }

        // `[control]` 을 띄우고 제어 서버 주소를 한 번 해석한다 (control_plane.md 8.2,
        // 8.4 의 2번). 해석은 그 스레드가 하고 여기서는 결과를 기다린다. 해석이 UDP bind(3번)
        // 보다 먼저다. 그래서 해석에 실패하면 socket.bind 줄이 나오지 않는다.
        //
        // **해석 실패는 기동 실패다. 재시도하지 않는다.** FR-13 의 실패 코드가 아니다.
        // ERROR 한 줄과 0 이 아닌 종료 코드로 끝난다 (control_plane.md 8.2).
        const auto& server = *args.server;
        control = sangtachi::control::ControlChannel::start(server.host, server.port, *args.server_pin,
                                                            shutdown_event.get(), counters);
        if (!control) {
            emit_op_error("ControlChannel.start", 0);
            return kStartupFailure;
        }
        const auto resolved = control->wait_resolved();
        if (!resolved) {
            const sangtachi::LogField fields[] = {
                sangtachi::field("reason", std::string_view("resolve_failed")),
                sangtachi::field("host", server.host),
                sangtachi::field("port", static_cast<std::uint64_t>(server.port)),
            };
            sangtachi::emit(sangtachi::LogLevel::Error, "control.server", fields);
            return kStartupFailure;
        }
        {
            const sangtachi::LogField fields[] = {
                sangtachi::field("host", server.host),
                sangtachi::field("resolved", resolved->to_string()),
            };
            sangtachi::emit(sangtachi::LogLevel::Info, "control.server", fields);
        }

        // DNS 를 기다리는 동안 종료가 신호됐으면 소켓도 루프도 만들지 않는다. 역할 인자의
        // 로비 명령도 내지 않는다. 아래의 정상 종료 경로(카운터 전량, 정리 완료, join)로 간다.
        const sangtachi::platform::WaitHandle shutdown_handles[] = {shutdown_event.get()};
        const bool stopped_during_startup =
            sangtachi::platform::wait_any(
                std::span<const sangtachi::platform::WaitHandle>(shutdown_handles, 1), 0)
                .status != sangtachi::platform::WaitStatus::Timeout;
        // 가상 어댑터 (architecture.md 7장 어댑터 수명의 기동 단계). **이 블록이 닫힐 때 닫힌다.**
        // 그 자리가 concurrency.md 7장 종료의 (5)(6) 이다. 카운터 전량(4) 뒤, 정리 완료(7) 앞이다.
        std::unique_ptr<sangtachi::platform::TunDevice> tun;
        if (!stopped_during_startup && !args.no_adapter) {
            if (const int code = open_adapter(tun, ui); code != 0) {
                return code;
            }
        }
        if (!stopped_during_startup) {
            const int code =
                run_client(args, counters, shutdown_event.get(), *control, records, tun.get(), ui,
                           uploader.get(), stamp);
            if (code != 0) {
                return code;
            }
        }

        // concurrency.md 7장 종료의 (4). 카운터 전량을 낸다. `[telemetry]` 가 올린 값을 먼저 옮긴다.
        if (uploader) {
            counters.set(sangtachi::Counter::TelemetryUploadFailed, uploader->upload_failed());
        }
        sangtachi::emit_all(counters);

        // 같은 장의 (5)(6). 세션을 닫고 주소와 경로를 지우고 어댑터를 닫는다.
        if (tun) {
            if (const auto failed = tun->close(); !failed.op.empty()) {
                const sangtachi::LogField fields[] = {
                    sangtachi::field("reason", std::string_view("clear_address")),
                    sangtachi::field("op", failed.op),
                    sangtachi::field("code", static_cast<std::uint64_t>(failed.code)),
                };
                sangtachi::emit(sangtachi::LogLevel::Warn, "adapter.error", fields);
            }
            const sangtachi::LogField fields[] = {sangtachi::field("name", sangtachi::adapter::kName)};
            sangtachi::emit(sangtachi::LogLevel::Info, "adapter.close", fields);
        }

    } catch (const sangtachi::network::WsaStartupError& e) {
        emit_socket_error("WSAStartup", e.code());
        return kStartupFailure;
    }

    // concurrency.md 7장 종료의 (7). 정리가 끝났음을 콘솔 제어 핸들러에게 알린다. 창
    // 닫기로 들어온 경우 그 핸들러가 이것을 보고 반환하고, 그 순간 OS 가 프로세스를 끝낸다.
    //
    // **try 블록 밖이다.** 그 블록이 닫힐 때 루프와 소켓과 콘솔 세션과 Winsock 이 소멸하고,
    // 그것이 끝난 뒤에 신호해야 한다. 안에서 신호하면 핸들러가 먼저 반환해 OS 가 소멸자를
    // 돌기 전에 프로세스를 끝낼 수 있다. Phase 1 에는 소켓과 Winsock 해제뿐이지만 Phase 6
    // 의 어댑터 정리가 같은 자리에 들어온다. 기동 실패 경로는 이 줄에 닿지 않는다.
    //
    // Phase 3 부터 Winsock 의 실제 해제는 이 줄 뒤다. `[control]` 의 채널이 참조 하나를 따로
    // 들고 아래 join 뒤에 놓는다. 블록이 닫힐 때 줄어드는 것은 이 함수의 참조뿐이다.
    ui.cleanup_done(g_log_name);
    // 같은 (7). `[telemetry]` 는 이것을 보고 큐에 남은 레코드를 비운다.
    if (uploader) {
        uploader->cleanup_done();
    }

    // concurrency.md 7장 종료의 (8). `[control]` 을 join 한다. 종료 이벤트는 이미 신호돼
    // 있다(quit, 콘솔 제어 핸들러, 대기 실패). `[control]` 은 그것을 보면 진행 중인 요청을 버리고 돌아온다.
    //
    // **상한을 넘기면 `_exit` 로 즉시 끝낸다.** 상한을 실제로 강제하는 것은 소켓 시간 제한이
    // 아니라 이것이다. 정리는 (7) 에서 이미 끝났으므로 안전하다. 표준 출력과 표준 오류는
    // `_exit` 가 비우지 않으므로 먼저 비운다. 종료 코드는 정상 종료와 같은 0 이다. 문서가
    // 정했다 (concurrency.md 7장 종료).
    //
    // 상한은 두 스레드 합계다. `[control]` 이 쓰고 남은 만큼을 `[telemetry]` 가 쓴다.
    const auto join_start = sangtachi::platform::monotonic_ms();
    const auto remaining = [join_start]() -> std::uint32_t {
        const auto spent = sangtachi::platform::monotonic_ms() - join_start;
        return spent >= kJoinCapMs ? 0 : static_cast<std::uint32_t>(kJoinCapMs - spent);
    };
    if ((control && !control->join_for(remaining())) || (uploader && !uploader->join_for(remaining()))) {
        std::cout.flush();
        std::fflush(stdout);
        std::fflush(stderr);
        std::_Exit(0);
    }
    // 여기서 채널이 사라지며 마지막 Winsock 참조를 놓는다.
    uploader.reset();
    control.reset();

    return 0;
}

// run_process_body 와 `[telemetry]`. 텔레메트리 스레드는 이 함수가 든다. 본체가 종료 절차 (8)까지 가면 거기서 join 하고
// 놓는다. 그 전에 0 이 아닌 코드로 돌아오면 여기서 같은 상한으로 join 하고, 넘기면 그 코드로 `_exit` 한다
// (concurrency.md 7장 종료). 소멸자의 join 은 상한이 없다.
int run_process(sangtachi::Args args, sangtachi::ClientUi& ui,
                sangtachi::platform::WaitHandle supplied_shutdown) {
    sangtachi::Counters counters;
    std::unique_ptr<sangtachi::telemetry::Uploader> uploader;
    const int code = run_process_body(std::move(args), ui, supplied_shutdown, counters, uploader);
    if (uploader) {
        uploader->stop();
        if (!uploader->join_for(kJoinCapMs)) {
            std::cout.flush();
            std::fflush(stdout);
            std::fflush(stderr);
            std::_Exit(code);
        }
    }
    return code;
}

}  // namespace

int sangtachi::run_client_process(Args args, ClientUi& ui, platform::WaitHandle shutdown_event) {
    const int code = run_process(std::move(args), ui, shutdown_event);
    if (code != 0) {
        ui.startup_failed(g_log_name);
    }
    return code;
}
