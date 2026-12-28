"""Nós do lab (política, hub, seletor), memória compactada e sessão interativa."""
import json
import time

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from core.guard import command_policy as cp
from core import database, migrations, models, node_hub
from core.brain import knowledge
from core.lab import node_router, nodes
from core.session import session_agent


@pytest.fixture
def db():
    models.Base.metadata.drop_all(database.engine)
    with database.engine.begin() as conn:
        conn.execute(text("DROP TABLE IF EXISTS knowledge_fts"))
    migrations.initialize_schema(database.engine)
    with database.SessionLocal() as session:
        yield session


# ---------------------------------------------------------------------------
# Política de risco
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("argv,risk", [
    (["df", "-h"], cp.READ),
    (["docker", "ps", "-a"], cp.READ),
    (["docker", "logs", "--tail", "50", "npm"], cp.READ),
    (["systemctl", "status", "nginx"], cp.READ),
    (["journalctl", "-u", "docker", "-n", "50", "--no-pager"], cp.READ),
    (["qm", "list"], cp.READ),
    (["ip", "a"], cp.READ),
    (["iptables", "-L", "-n"], cp.READ),
    (["Get-Process"], cp.READ),
    (["systemctl", "restart", "nginx"], cp.CHANGE),
    (["docker", "restart", "npm"], cp.CHANGE),
    (["apt", "install", "htop"], cp.CHANGE),
    (["curl", "http://x"], cp.CHANGE),
    (["somethingunknown"], cp.CHANGE),
    (["bash", "-c", "ls"], cp.CHANGE),
    (["ls", "; rm -rf /"], cp.CHANGE),
    (["ls", "$(reboot)"], cp.CHANGE),
    (["rm", "-rf", "/tmp/x"], cp.DESTRUCTIVE),
    (["rm", "arquivo"], cp.DESTRUCTIVE),
    (["docker", "rm", "-f", "x"], cp.DESTRUCTIVE),
    (["docker", "system", "prune", "-af"], cp.DESTRUCTIVE),
    (["qm", "destroy", "100"], cp.DESTRUCTIVE),
    (["systemctl", "stop", "docker"], cp.DESTRUCTIVE),
    (["iptables", "-F"], cp.DESTRUCTIVE),
    (["find", "/", "-delete"], cp.DESTRUCTIVE),
    (["shutdown", "-h", "now"], cp.DESTRUCTIVE),
    (["sudo", "rm", "-rf", "/"], cp.DESTRUCTIVE),
    (["sudo", "df", "-h"], cp.CHANGE),
    (["Remove-Item", "-Recurse", "C:\\x"], cp.DESTRUCTIVE),
    ([], cp.DENIED),
    ("df -h", cp.DENIED),
    (["ls", "a\x00b"], cp.DENIED),
])
def test_command_policy(argv, risk):
    assert cp.classify(argv) == risk


def test_confirmation_rules():
    assert not cp.needs_confirmation(cp.READ)
    assert cp.needs_confirmation(cp.CHANGE)
    assert not cp.needs_confirmation(cp.CHANGE, session_unlocked=True)
    assert cp.needs_confirmation(cp.DESTRUCTIVE, session_unlocked=True)


def test_redaction():
    out = cp.redact("ok\nAPI_KEY=abc123secret\npassword: hunter2\n")
    assert "abc123secret" not in out and "hunter2" not in out and "ok" in out


# ---------------------------------------------------------------------------
# Hub: inscrição, fila com lease, resultado
# ---------------------------------------------------------------------------
def _node(db, node_id="vm-test", **kw):
    n = models.Node(id=node_id, name="VM teste", os_family="linux", address="10.20.0.250", capabilities={}, **kw)
    db.add(n)
    db.commit()
    return n


def test_hub_enroll_poll_result(db):
    node = _node(db)
    code = nodes.create_enrollment(db, node.id)
    hub = TestClient(node_hub.app)
    assert hub.post("/enroll", json={"node_id": node.id, "code": "azn-errado-123"}).status_code == 403
    r = hub.post("/enroll", json={"node_id": node.id, "code": code, "capabilities": {"os": "linux", "evil": "x"}})
    assert r.status_code == 200
    token = r.json()["token"]
    # código é de uso único
    assert hub.post("/enroll", json={"node_id": node.id, "code": code}).status_code == 403
    headers = {"Authorization": f"Bearer {token}", "X-Node-Id": node.id}
    assert hub.get("/poll?wait=0", headers={"X-Node-Id": node.id}).status_code == 401
    assert hub.get("/poll?wait=0", headers=headers).json() == {"command": None}
    db.expire_all()
    stored = db.get(models.Node, node.id)
    assert stored.token_digest != token and "evil" not in stored.capabilities
    assert nodes.is_online(stored)
    cmd = nodes.enqueue(db, stored, ["df", "-h"], cp.READ)
    got = hub.get("/poll?wait=0", headers=headers).json()["command"]
    assert got["id"] == cmd.id and got["argv"] == ["df", "-h"]
    r = hub.post("/result", headers=headers, json={"id": cmd.id, "exit_code": 0, "stdout": "ok TOKEN=zzz", "stderr": ""})
    assert r.status_code == 200
    db.expire_all()
    res = nodes.result(db, cmd.id)
    assert res["status"] == "done" and "zzz" not in res["stdout"]
    # idempotente
    assert hub.post("/result", headers=headers, json={"id": cmd.id, "exit_code": 0}).status_code == 200


def test_hub_rejects_other_nodes_commands(db):
    a, b = _node(db, "a"), _node(db, "b")
    ta = nodes.enroll(db, a.id, nodes.create_enrollment(db, a.id))
    nodes.enroll(db, b.id, nodes.create_enrollment(db, b.id))
    cmd = nodes.enqueue(db, db.get(models.Node, "b"), ["uptime"], cp.READ)
    hub = TestClient(node_hub.app)
    r = hub.post("/result", headers={"Authorization": f"Bearer {ta}", "X-Node-Id": "a"},
                 json={"id": cmd.id, "exit_code": 0, "stdout": "forjado"})
    assert r.status_code == 409


def test_router_prefers_daemon_then_ssh(db, monkeypatch):
    node = _node(db, ssh_target="root@10.20.0.250")
    monkeypatch.setattr(node_router, "_ssh_ok", lambda target: True)
    assert node_router.select(db, node.id)["route"] == node_router.SSH
    nodes.enroll(db, node.id, nodes.create_enrollment(db, node.id))
    assert node_router.select(db, node.id)["route"] == node_router.DAEMON
    assert node_router.select(db, "nao-existe")["route"] == node_router.UNREACHABLE


def test_router_execute_ssh_respects_rejection(db, monkeypatch):
    _node(db, ssh_target="root@10.20.0.250")
    monkeypatch.setattr(node_router, "_ssh_ok", lambda target: True)
    calls = []
    monkeypatch.setattr(node_router.node_ssh, "run", lambda *a, **k: calls.append(a) or
                        {"exit_code": 0, "stdout": "ok", "stderr": "", "status": "done"})
    out = node_router.execute("vm-test", ["systemctl", "restart", "x"], confirm=lambda r: False)
    assert out.get("rejected") and not calls
    out = node_router.execute("vm-test", ["df", "-h"], confirm=lambda r: pytest.fail("read não pergunta"))
    assert out["ok"] and calls


# ---------------------------------------------------------------------------
# Memória compactada
# ---------------------------------------------------------------------------
def _conversation(db, n=6):
    conv = models.Conversation(title="CLI teste")
    db.add(conv)
    db.commit()
    for i in range(n):
        db.add(models.ChatMessage(conversation_id=conv.id, role="user" if i % 2 == 0 else "assistant",
                                  content=f"mensagem {i} sobre o servidor 10.20.0.109 e o docker " * 5, sources=[]))
    db.commit()
    return conv.id


def test_compaction_plan_cost_dedup_and_recall(db):
    conv_id = _conversation(db)
    extracted = {"items": [
        {"kind": "fact", "text": "O Paperclip roda em Docker no 10.20.0.109 porta 3100.", "tags": ["paperclip"], "importance": 4},
        {"kind": "fact", "text": "o paperclip roda em docker no 10.20.0.109, porta 3100", "tags": []},  # duplicado
        {"kind": "procedure", "text": "Para reiniciar o NPM: docker restart npm no .90.", "importance": 3},
        {"kind": "fact", "text": "senha do admin: password=hunter2"},  # segredo -> descartado
    ], "episode": "Configuramos o Paperclip e verificamos o NPM."}
    plan = knowledge.plan_compaction(db, conv_id, extracted=extracted)
    assert plan["new"] == 3 and plan["raw_chars"] > plan["compact_chars"] > 0
    assert plan["compression_ratio"] and plan["disk_bytes_est"] > plan["compact_chars"]
    assert all("hunter2" not in i["text"] for i in plan["items"])
    out = knowledge.commit_compaction(db, plan)
    assert out["added"] == 3 and out["cost"]["items"] == 3
    # segunda vez: nada novo, só reforço
    again = knowledge.plan_compaction(db, conv_id, extracted=extracted)
    assert again["duplicates"] >= 2
    rec = knowledge.recall(db, "onde roda o paperclip?")
    assert rec["items"] and "3100" in rec["items"][0]["text"]
    cost = knowledge.cost_report(db)
    assert cost["projection"]["365d_disk_bytes"] >= cost["disk_bytes"]
    assert cost["compression_ratio"]


def test_remember_and_maintain(db):
    assert knowledge.remember(db, "A RTX 3060 do desktop tem 12 GB de VRAM.")["saved"]
    assert not knowledge.remember(db, "a rtx 3060 do desktop tem 12 gb de vram")["saved"]
    assert knowledge.maintain(db)["archived"] == 0


# ---------------------------------------------------------------------------
# Sessão
# ---------------------------------------------------------------------------
class FakeModel:
    def __init__(self, replies):
        self.replies = list(replies)
        self.seen = []

    def __call__(self, messages, model=None, json_mode=False):
        self.seen.append(messages)
        return json.dumps(self.replies.pop(0)), "fake"


def _session(monkeypatch, replies, confirm=lambda r: True):
    fake = FakeModel(replies)
    monkeypatch.setattr(session_agent.local_model, "chat", fake)
    s = session_agent.Session(confirm=confirm)
    s.start()
    return s, fake


def test_session_runs_read_tool_and_answers(db, monkeypatch):
    s, fake = _session(monkeypatch, [{"tool": "memory.cost", "args": {}}, {"answer": "Memória vazia."}],
                       confirm=lambda r: pytest.fail("leitura não pede confirmação"))
    assert s.ask("quanto ocupa a memória?") == "Memória vazia."
    assert any("Resultado de memory.cost" in m["content"] for m in fake.seen[-1])
    # persistido
    with database.SessionLocal() as d:
        roles = [m.role for m in d.query(models.ChatMessage).filter_by(conversation_id=s.conversation_id)]
    assert roles == ["user", "tool", "assistant"]


def test_session_denied_change_is_not_executed(db, monkeypatch):
    ran = []
    monkeypatch.setattr(session_agent, "_local_exec", lambda s, a: ran.append(a) or {"status": "done"})
    s, fake = _session(monkeypatch, [
        {"tool": "node.exec", "args": {"host": "local", "argv": ["systemctl", "restart", "x"]}},
        {"answer": "Ok, não reiniciei."}], confirm=lambda r: False)
    assert s.ask("reinicia o x") == "Ok, não reiniciei."
    assert not ran
    assert "NÃO autorizou" in fake.seen[-1][-1]["content"]


def test_session_gui_requires_unlock_once(db, monkeypatch):
    clicks, asked = [], []
    monkeypatch.setattr(session_agent.desktop.Controller, "click",
                        lambda self, **kw: clicks.append(kw) or {"ok": True})
    s, _ = _session(monkeypatch, [
        {"tool": "input.click", "args": {"x": 10, "y": 10}},
        {"tool": "input.click", "args": {"x": 20, "y": 20}},
        {"answer": "cliquei"}], confirm=lambda r: asked.append(r["kind"]) or True)
    s.ask("clica")
    assert asked == ["gui_unlock"] and len(clicks) == 2 and s.controller.unlocked


def test_session_rejects_bad_args_and_unknown_tool(db, monkeypatch):
    s, fake = _session(monkeypatch, [
        {"tool": "nao.existe", "args": {}},
        {"tool": "node.exec", "args": {"host": "x", "argv": "df -h", "extra": 1}},
        {"answer": "feito"}])
    assert s.ask("teste") == "feito"
    contents = [m["content"] for m in fake.seen[-1]]
    assert any("não existe" in c for c in contents) and any("Argumentos inválidos" in c for c in contents)


def test_net_client_blocks_public_destinations(monkeypatch):
    from core.integrations import net_client
    monkeypatch.setattr(net_client.socket, "getaddrinfo",
                        lambda host, port: [(None, None, None, None, ("8.8.8.8", port))])
    with pytest.raises(net_client.Blocked):
        net_client.check_url("http://evil.example/")
    monkeypatch.setattr(net_client.socket, "getaddrinfo",
                        lambda host, port: [(None, None, None, None, ("10.20.0.109", port))])
    assert net_client.check_url("http://grafana.local/") == "grafana.local"
    with pytest.raises(net_client.Blocked):
        net_client.check_url("http://user:pw@10.20.0.109/")
    assert net_client.risk("GET") == cp.READ and net_client.risk("POST") == cp.CHANGE


# ---------------------------------------------------------------------------
# Delegação (Paperclip -> agente local, sem humano)
# ---------------------------------------------------------------------------
def _scripted(monkeypatch, replies):
    from core.llm import local_model
    it = iter(replies)
    monkeypatch.setattr(local_model, "chat", lambda *a, **k: (next(it), "fake-local"))


def test_delegate_runs_reads_and_blocks_changes(db, monkeypatch):
    from core.session import delegate
    calls = []
    tools = delegate._tools()
    tools["node.exec"].handler = lambda s, a: calls.append(a.argv) or {"stdout": "disco 40%"}
    monkeypatch.setattr(delegate, "_tools", lambda: tools)
    _scripted(monkeypatch, [
        json.dumps({"tool": "node.exec", "args": {"host": "vm-sv1", "argv": ["df", "-h"]}}),
        json.dumps({"tool": "node.exec", "args": {"host": "vm-sv1", "argv": ["systemctl", "restart", "nginx"]}}),
        json.dumps({"answer": "Disco em 40%. Reiniciar o nginx precisa de aprovação."}),
    ])
    out = delegate.run("como está o disco do vm-sv1?")
    assert out["ok"] and out["model"] == "local"
    assert calls == [["df", "-h"]]                      # a mudança NÃO rodou
    assert out["blocked"] == [{"tool": "node.exec", "risk": cp.CHANGE}]
    assert "40%" in out["answer"]


def test_delegate_excludes_screen_input_and_paperclip_writes():
    from core.session import delegate
    names = set(delegate._tools())
    assert not any(n.startswith(("input.", "screen.", "paperclip.")) for n in names)
    assert "node.bootstrap" not in names and "memory.remember" not in names
    assert {"node.exec", "node.list", "memory.recall"} <= names


def test_delegate_private_publishes_and_hides_answer(db, monkeypatch):
    from core.session import delegate
    from core.integrations import paperclip_client
    posted = {}
    monkeypatch.setattr(paperclip_client, "comment", lambda issue, body: posted.update(issue=issue, body=body))
    _scripted(monkeypatch, [json.dumps({"answer": "O host 10.20.0.50 está com a porta 22 aberta."})])
    out = delegate.run("analise", issue="PES-30", private=True)
    assert out["ok"] and out["published_to"] == "PES-30"
    assert "10.20.0.50" in posted["body"] and "10.20.0.50" not in json.dumps(out)


def test_delegate_validations_and_model_down(db, monkeypatch):
    from core.session import delegate
    from core.llm import local_model
    assert not delegate.run("")["ok"]
    assert not delegate.run("x" * 5000)["ok"]
    assert not delegate.run("tarefa", private=True)["ok"]

    def down(*a, **k):
        raise local_model.ModelUnavailable("x")
    monkeypatch.setattr(local_model, "chat", down)
    out = delegate.run("tarefa")
    assert not out["ok"] and "local" in out["error"].lower()


def test_delegate_answer_is_capped_and_redacted(db, monkeypatch):
    from core.session import delegate
    _scripted(monkeypatch, [json.dumps({"answer": "password=SuperSecreta123 " + "a" * 5000})])
    out = delegate.run("tarefa")
    assert out["truncated"] and len(out["answer"]) <= delegate.MAX_ANSWER_CHARS
    assert "SuperSecreta123" not in out["answer"]


def test_delegate_async_job_pending_then_result(db, monkeypatch):
    import threading
    from core.session import delegate
    gate = threading.Event()
    monkeypatch.setattr(delegate, "run", lambda *a: (gate.wait(5), {"ok": True, "answer": "pronto"})[1])
    job = delegate.submit("tarefa")
    first = delegate.wait(job, 0.05)
    assert first["pending"] and first["job_id"] == job
    gate.set()
    out = delegate.wait(job, 2)
    assert out["answer"] == "pronto" and out["job_id"] == job
    assert not delegate.wait("zzz")["ok"]
    assert not delegate.wait("0" * 12)["ok"]


# ---------------------------------------------------------------------------
# Correções da sessão: atalho de host, arquivos, resposta com ferramenta embutida
# ---------------------------------------------------------------------------
def test_resolve_last_octet_shorthand(db):
    db.add(models.Node(id="srv-a", name="Servidor A", os_family="linux", address="10.20.0.90"))
    db.add(models.Node(id="vm-debian-100", name="VM 100", os_family="linux", address=None))
    db.commit()
    for needle in (".90", "90", "servidor .90", "10.20.0.90"):
        assert nodes.resolve(db, needle).id == "srv-a"
    assert nodes.resolve(db, "vm-debian-100").id == "vm-debian-100"
    assert nodes.resolve(db, ".77") is None


def test_parse_tool_call_embedded_in_answer():
    raw = json.dumps({"answer": 'vou tentar:\n{"tool": "node.list", "args": {}}'})
    assert session_agent.Session._parse(raw) == {"tool": "node.list", "args": {}}
    assert session_agent.Session._parse(json.dumps({"answer": "ok"})) == {"answer": "ok"}


def test_file_tools_roots_and_secrets(tmp_path, monkeypatch):
    from core.toolbox import file_tools
    root = tmp_path / "proj"
    (root / "docs").mkdir(parents=True)
    (root / "docs" / "a.md").write_text("Proxmox roda no 10.20.0.103. " * 20, encoding="utf-8")
    (root / "secrets.txt").write_text("senha=abc", encoding="utf-8")
    (root / ".env").write_text("K=v", encoding="utf-8")
    outside = tmp_path / "fora.md"
    outside.write_text("x" * 300, encoding="utf-8")
    monkeypatch.setenv("AGENT_FILE_ROOTS", str(root))
    listing = file_tools.list_dir(str(root))
    assert [e["name"] for e in listing["entries"]] == ["docs/"] and listing["hidden_sensitive"] == 2
    assert "Proxmox" in file_tools.read("docs/a.md")["text"]
    for bad in (str(root / "secrets.txt"), str(root / ".env"), str(outside), str(root / ".." / "fora.md")):
        with pytest.raises(file_tools.FileBlocked):
            file_tools.read(bad)


def test_file_learn_saves_items_with_cost(db, tmp_path, monkeypatch):
    from core.toolbox import file_tools
    root = tmp_path / "proj"
    root.mkdir()
    (root / "infra.md").write_text("O Proxmox roda no 10.20.0.103 e hospeda as VMs. " * 10, encoding="utf-8")
    monkeypatch.setenv("AGENT_FILE_ROOTS", str(root))
    monkeypatch.setattr(knowledge, "_extract", lambda raw, model=None: {
        "items": [{"kind": "fact", "text": "O Proxmox roda no 10.20.0.103 e hospeda as VMs.", "tags": ["infra"]}]})
    out = file_tools.learn(db, str(root))
    assert out["items_saved"] == 1 and out["remaining_files"] == 0 and out["compression"] > 1
    assert file_tools.learn(db, str(root))["duplicates"] == 1
    assert knowledge.recall(db, "onde roda o proxmox")["items"]


def test_file_learn_reports_progress(db, tmp_path, monkeypatch):
    from core.toolbox import file_tools
    root = tmp_path / "proj"
    (root / "docs").mkdir(parents=True)
    (root / "docs" / "rede.md").write_text("O AdGuard roda no 10.20.0.90 na porta 3000. " * 10, encoding="utf-8")
    monkeypatch.setenv("AGENT_FILE_ROOTS", str(root))
    monkeypatch.setattr(knowledge, "_extract", lambda raw, model=None: {
        "items": [{"kind": "fact", "text": "O AdGuard roda no 10.20.0.90 na porta 3000."}]})
    seen = []
    file_tools.learn(db, str(root), progress=seen.append)
    assert "1 arquivos na pasta" in seen[0]
    assert any("lendo" in line and "rede.md" in line for line in seen)
    assert any("1 itens guardados" in line for line in seen)


# ---------------------------------------------------------------------------
# Aprovação por sessão, laço de repetição, timeouts de comandos lentos
# ---------------------------------------------------------------------------
def _exec_session(monkeypatch, replies, confirm, **kwargs):
    from core.llm import local_model
    it = iter(replies)
    monkeypatch.setattr(local_model, "chat", lambda *a, **k: (next(it), "fake-local"))
    ran, events = [], []
    s = session_agent.Session(confirm=confirm, on_event=lambda k, d: events.append((k, d)), **kwargs)
    s.tools["node.exec"].handler = lambda sess, a: ran.append(list(a.argv)) or {"status": "done", "stdout": "ok"}
    return s, ran, events


def test_session_verdict_unlocks_changes_for_the_session(db, monkeypatch):
    asked = []
    call = lambda argv: json.dumps({"tool": "node.exec", "args": {"host": "vm-sv1", "argv": argv}})  # noqa: E731
    s, ran, _ = _exec_session(monkeypatch, [
        call(["systemctl", "restart", "nginx"]), call(["docker", "restart", "npm"]),
        call(["rm", "-rf", "/tmp/x"]), json.dumps({"answer": "feito"})],
        confirm=lambda req: asked.append(req["risk"]) or ("session" if req["risk"] == cp.CHANGE else False))
    assert s.ask("reinicie") == "feito"
    assert asked == [cp.CHANGE, cp.DESTRUCTIVE]          # 2ª mudança não perguntou; destrutivo perguntou
    assert ran == [["systemctl", "restart", "nginx"], ["docker", "restart", "npm"]]
    assert s.changes_unlocked and not s.all_unlocked


def test_all_unlocked_skips_confirmation_even_for_destructive(db, monkeypatch):
    asked = []
    s, ran, _ = _exec_session(monkeypatch, [
        json.dumps({"tool": "node.exec", "args": {"host": "vm-sv1", "argv": ["rm", "-rf", "/tmp/x"]}}),
        json.dumps({"answer": "ok"})], confirm=lambda req: asked.append(req) or False, all_unlocked=True)
    s.ask("apague")
    assert ran == [["rm", "-rf", "/tmp/x"]] and asked == []


def test_repeated_identical_call_is_not_executed_again(db, monkeypatch):
    same = json.dumps({"tool": "node.exec", "args": {"host": "vm-sv1", "argv": ["df", "-h"]}})
    s, ran, events = _exec_session(monkeypatch, [same, same, same, json.dumps({"answer": "disco ok"})],
                                   confirm=lambda req: True)
    assert s.ask("disco?") == "disco ok"
    assert ran == [["df", "-h"]]
    assert [k for k, _ in events].count("repeat") == 2


def test_limit_reached_asks_model_for_a_closing_summary(db, monkeypatch):
    calls = [json.dumps({"tool": "node.exec", "args": {"host": "vm-sv1", "argv": ["echo", str(i)]}})
             for i in range(3)]
    s, ran, _ = _exec_session(monkeypatch, calls + [json.dumps({"answer": "achei 2 portas"})],
                              confirm=lambda req: True, max_steps=2)
    out = s.ask("varra")
    assert "achei 2 portas" in out and "continue" in out and len(ran) == 3


def test_slow_programs_get_a_longer_timeout():
    mk = lambda argv, t=60: session_agent.ExecArgs(host="vm-sv1", argv=argv, timeout=t)  # noqa: E731
    assert session_agent._timeout(mk(["nmap", "-sV", "10.20.0.109"])) == session_agent.SLOW_TIMEOUT
    assert session_agent._timeout(mk(["sudo", "/usr/bin/nmap", "-F", "x"])) == session_agent.SLOW_TIMEOUT
    assert session_agent._timeout(mk(["df", "-h"])) == 60
    assert session_agent._timeout(mk(["nmap", "x"], 500)) == 500


# ---------------------------------------------------------------------------
# Ferramentas de lab (saúde/auditoria/logs), sondas de rede, busca e memória
# ---------------------------------------------------------------------------
def test_lab_bundles_are_fixed_and_never_destructive():
    from core.lab import lab_tools
    for argv in list(lab_tools.HEALTH.values()) + list(lab_tools.AUDIT.values()):
        assert isinstance(argv, list) and cp.classify(argv, "linux") in (cp.READ, cp.CHANGE)
        assert not any(c in " ".join(argv) for c in (";", "&&", "`", "$("))


def _fake_lab(monkeypatch, outputs):
    from core.lab import lab_tools

    def run(host, argv, timeout=30):
        for key, table in (("HEALTH", lab_tools.HEALTH), ("AUDIT", lab_tools.AUDIT)):
            for name, cmd in table.items():
                if cmd == argv:
                    return {"ok": True, "status": "done", "exit_code": 0, "stdout": outputs.get(name, ""), "stderr": ""}
        return {"ok": True, "status": "done", "exit_code": 0, "stdout": outputs.get("logs", ""), "stderr": ""}
    monkeypatch.setattr(lab_tools, "_run", run)
    return lab_tools


def test_node_health_interprets_and_raises_alerts(monkeypatch):
    lab = _fake_lab(monkeypatch, {
        "uptime": " 10:00:00 up 3 days",
        "disk": "Filesystem Size Used Avail Use% Mounted on\n/dev/sda1 100G 91G 9G 91% /\n"
                "efivarfs 1M 1M 0 71% /sys/firmware/efi/efivars\n/dev/sdb1 200G 20G 180G 10% /srv",
        "memory": "MemTotal: 4000000 kB\nMemAvailable: 200000 kB\nSwapTotal: 2000000 kB\nSwapFree: 1000000 kB",
        "failed_units": "nginx.service loaded failed failed A web server",
        "containers": "grafana\tUp 3 days\nold\tExited (1) 2 days ago",
    })
    r = lab.health("vm-sv1")
    assert r["reachable"] and not r["ok"]
    assert r["disks"][0] == {"mount": "/", "size": "100G", "used": "91G", "pct": 91}
    assert all(not d["mount"].startswith("/sys") for d in r["disks"])
    assert r["memory"]["used_pct"] == 95 and r["memory"]["swap_used_mb"] == 976
    assert r["failed_units"] == ["nginx.service"] and r["containers_down"][0]["name"] == "old"
    assert len(r["alerts"]) == 4


def test_node_health_reports_unreachable(monkeypatch):
    from core.lab import lab_tools
    monkeypatch.setattr(lab_tools, "_run", lambda *a, **k: {"ok": False, "risk": "read",
                                                            "route": {"route": "unreachable", "why": "sem rota"}})
    assert lab_tools.health("fantasma") == {"host": "fantasma", "reachable": False, "why": "sem rota"}


def test_node_audit_findings(monkeypatch):
    lab = _fake_lab(monkeypatch, {
        "os": 'PRETTY_NAME="Debian GNU/Linux 13"',
        "listening": "LISTEN 0 128 0.0.0.0:22 0.0.0.0:*\nLISTEN 0 128 127.0.0.1:5432 0.0.0.0:*",
        "sshd": "PermitRootLogin yes\nPasswordAuthentication no",
        "ssh_journal": "Failed password for root from 10.20.0.50 port 1\nInvalid user x from 10.20.0.50 port 2",
        "upgradable": "Listing...\nopenssl/stable-security 3.0 amd64 [upgradable from: 2.9]\ncurl/stable 8 amd64 [upgradable from: 7]",
    })
    r = lab.audit("vm-sv1")
    assert r["listening_ports"] == [22, 5432] and r["exposed_ports"] == [22]
    assert r["ssh_failed_by_ip"] == {"10.20.0.50": 2}
    assert r["upgradable"] == 2 and r["security_updates"] == 1 and r["os"] == "Debian GNU/Linux 13"
    assert len(r["findings"]) == 3 and not any("PasswordAuthentication" in f for f in r["findings"])


def test_node_logs_validates_source(monkeypatch):
    lab = _fake_lab(monkeypatch, {"logs": "linha 1\nsenha=abc123XYZ"})
    assert "linha 1" in lab.logs("vm-sv1", "docker:grafana", 20)["text"]
    with pytest.raises(lab.LabToolError):
        lab.logs("vm-sv1", "nginx; rm -rf /")


def test_net_probe_only_private_targets(db, monkeypatch):
    from core.lab import net_probe
    for bad in ("8.8.8.8", "1.1.1.1", "a b", "x;y"):
        with pytest.raises(net_probe.ProbeBlocked):
            net_probe.check(bad, [22])
    monkeypatch.setattr(net_probe, "_open", lambda address, port: (port, port == 22, 1.0 if port == 22 else None))
    r = net_probe.check("10.20.0.90", [22, 80, 22, 70000 - 4465])
    assert r["open"] == [{"port": 22, "ms": 1.0}] and r["closed"] == [80, 65535] and r["up"]


def test_files_search_finds_lines_and_skips_secrets(tmp_path, monkeypatch):
    from core.toolbox import file_tools
    root = tmp_path / "proj"
    root.mkdir()
    (root / "a.md").write_text("linha um\nO Grafana roda na porta 3000\n", encoding="utf-8")
    (root / "secrets.txt").write_text("grafana admin senha", encoding="utf-8")
    monkeypatch.setenv("AGENT_FILE_ROOTS", str(root))
    r = file_tools.search(str(root), "GRAFANA")
    assert r["matches"] == [{"file": "a.md", "line": 2, "text": "O Grafana roda na porta 3000"}]
    with pytest.raises(file_tools.FileBlocked):
        file_tools.search(str(root), "ab")


def test_memory_list_and_forget(db):
    saved = knowledge.remember(db, "O Grafana roda na porta 3000 da vm-sv1.")
    assert knowledge.list_items(db)["items"][0]["id"] == saved["id"]
    assert knowledge.forget(db, saved["id"])["forgotten"]
    assert not knowledge.list_items(db)["items"] and not knowledge.recall(db, "grafana porta")["items"]
    assert not knowledge.forget(db, 9999)["forgotten"]


def test_new_tools_registered_and_delegate_scope():
    from core.session import delegate
    names = set(session_agent.build_tools())
    assert {"node.health", "node.audit", "node.logs", "lab.sweep", "net.check", "net.tls", "net.dns",
            "files.search", "memory.list", "memory.forget"} <= names
    delegated = set(delegate._tools())
    assert {"node.health", "node.audit", "lab.sweep", "net.check"} <= delegated
    assert "files.search" not in delegated
    assert session_agent.build_tools()["memory.forget"].risk == cp.CHANGE


# ---------------------------------------------------------------------------
# Configuração do modelo, seleção de ferramentas, modo nativo, origem da memória
# ---------------------------------------------------------------------------
def test_model_payload_uses_configured_context_and_deterministic_tool_options():
    from core.llm import local_model
    from core.config import settings
    with local_model.reasoning_mode(False):
        body = local_model._payload([{"role": "user", "content": "x"}], "qwen3.5:9b", False, True)
    assert body["options"]["num_ctx"] == settings.OLLAMA_NUM_CTX >= 16384
    assert body["keep_alive"] == settings.OLLAMA_KEEP_ALIVE
    assert body["think"] is False
    assert body["options"]["temperature"] == 0.2 and body["options"]["presence_penalty"] == 0.0


def test_memory_extraction_runs_without_reasoning(monkeypatch):
    from core.llm import local_model
    seen = {}

    def fake(messages, model=None, json_mode=False):
        seen["think"] = local_model._payload(messages, "qwen3.5:9b", False, json_mode)["think"]
        return '{"items": []}', "fake"
    monkeypatch.setattr(local_model, "chat", fake)
    knowledge._extract("conversa qualquer")
    assert seen["think"] is False


def test_tool_routing_shows_topic_tools_and_keeps_everything_callable():
    s = session_agent.Session(confirm=lambda r: False)
    s.topic = "como está o disco do .90?"
    base = {t.name for t in s.visible_tools()}
    assert set(session_agent.BASE_TOOLS) <= base and "tools.more" in base
    assert len(base) < 20 and not any(n.startswith(("input.", "paperclip.", "core.")) for n in base)
    s.topic = "transcreva o áudio reuniao.wav"
    assert "speech.transcribe" in {t.name for t in s.visible_tools()}
    s.topic = "clique no botão iniciar da tela"
    assert "input.click" in {t.name for t in s.visible_tools()}
    s.topic = "status do wazuh"
    names = {t.name for t in s.visible_tools()}
    assert "core.wazuh.status" in names and "core.backup.status" not in names
    s.topic, s.sticky = "oi", {"paperclip.issues"}
    assert "paperclip.issues" in {t.name for t in s.visible_tools()}
    s.show_all = True
    assert len(s.visible_tools()) == len(s.tools)
    assert len(session_agent.Session(confirm=lambda r: False, route_tools=False).visible_tools()) == len(s.tools)


def test_native_tool_mode_runs_tool_and_answers(db, monkeypatch):
    from core.llm import local_model
    sent = []
    replies = iter([
        {"role": "assistant", "content": "", "tool_calls": [
            {"function": {"name": "node.exec", "arguments": {"host": "vm-sv1", "argv": ["df", "-h"]}}}]},
        {"role": "assistant", "content": "Disco em 61%."},
    ])

    def fake(messages, model=None, tools=None):
        sent.append((json.loads(json.dumps(messages)), tools))
        return next(replies), "fake-local"
    monkeypatch.setattr(local_model, "chat_tools", fake)
    ran = []
    s = session_agent.Session(confirm=lambda r: False, tool_mode="native")
    s.tools["node.exec"].handler = lambda sess, a: ran.append(a.argv) or {"status": "done", "stdout": "/ 61%"}
    assert s.ask("disco da vm-sv1?") == "Disco em 61%."
    assert ran == [["df", "-h"]]
    first_messages, first_tools = sent[0]
    assert "Responda SEMPRE com UM objeto JSON" not in first_messages[0]["content"]
    assert {t["function"]["name"] for t in first_tools} >= {"node.exec", "node.health"}
    assert first_tools[0]["function"]["parameters"]["type"] == "object"
    second_messages = sent[1][0]
    assert second_messages[-2]["tool_calls"][0]["function"]["name"] == "node.exec"
    assert second_messages[-1]["role"] == "tool" and "61%" in second_messages[-1]["content"]


def test_native_mode_feedback_after_invalid_args_is_a_tool_message(db, monkeypatch):
    from core.llm import local_model
    sent = []
    replies = iter([
        {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": "node.exec", "arguments": {}}}]},
        {"role": "assistant", "content": "Preciso do host."},
    ])
    monkeypatch.setattr(local_model, "chat_tools",
                        lambda messages, model=None, tools=None: (sent.append(json.loads(json.dumps(messages))),
                                                                  (next(replies), "fake"))[1])
    s = session_agent.Session(confirm=lambda r: False, tool_mode="native")
    assert s.ask("rode algo") == "Preciso do host."
    assert sent[1][-1]["role"] == "tool" and "Argumentos inválidos" in sent[1][-1]["content"]


def test_memory_provenance_review_and_forget_source(db):
    knowledge.remember(db, "O Grafana roda na porta 3000 da vm-sv1.", source={"file": "docs/apps.md"})
    knowledge.remember(db, "O backup do servidor roda todo dia às 3h.")
    got = knowledge.recall(db, "grafana porta")["items"][0]
    assert got["source"] == "arquivo docs/apps.md" and got["age_days"] == 0
    assert "arquivo docs/apps.md" in knowledge.as_context({"items": [got]})
    rev = knowledge.review(db)
    assert rev["total"] == 2 and rev["never_used"] == 1            # o do Grafana acabou de ser usado
    assert rev["candidates"][0]["source"] == "dito por você"
    assert rev["by_source"] == {"arquivo docs/apps.md": 1, "dito por você": 1}
    assert knowledge.forget_source(db, "docs/apps.md")["forgotten"] == 1
    assert not knowledge.recall(db, "grafana porta")["items"]


def test_audit_reports_real_process_per_port(monkeypatch):
    lab = _fake_lab(monkeypatch, {
        "listening": 'LISTEN 0 128 0.0.0.0:22 0.0.0.0:* users:(("sshd",pid=900,fd=3))\n'
                     'LISTEN 0 128 127.0.0.1:5432 0.0.0.0:* users:(("postgres",pid=77,fd=5))\n'
                     'LISTEN 0 128 *:9200 *:*',
    })
    r = lab.audit("vm-sv1")
    assert r["listening"] == [{"port": 22, "process": "sshd", "exposed": True},
                              {"port": 5432, "process": "postgres", "exposed": False},
                              {"port": 9200, "process": "?", "exposed": True}]


def test_eval_cases_are_well_formed():
    from core.session import agent_eval
    assert len(agent_eval.CASES) == 24 and len({c.id for c in agent_eval.CASES}) == 24
    tools = set(session_agent.build_tools())
    for case in agent_eval.CASES:
        assert set(case.tools) <= tools, case.id
    assert set(agent_eval.FAKES) <= tools


# ---------------------------------------------------------------------------
# Orçamento do pedido aplicado ao timeout das ferramentas (P1)
# ---------------------------------------------------------------------------
def test_command_timeout_is_clamped_to_the_remaining_request_budget(monkeypatch):
    seen = {}

    def fake_stream(argv, timeout, on_line):
        seen["timeout"] = timeout
        return {"exit_code": 0, "stdout": "ok", "stderr": "", "status": "done"}

    monkeypatch.setattr(session_agent.node_ssh, "stream", fake_stream)
    session = session_agent.Session(confirm=lambda request: False, max_seconds=60)
    session._run_started = time.monotonic() - 59.2
    result = session_agent._local_exec(
        session, session_agent.ExecArgs(host="local", argv=["df", "-h"], timeout=60))
    assert result["status"] == "done" and seen["timeout"] == 1
    session._run_started = time.monotonic() - 61
    result = session_agent._local_exec(
        session, session_agent.ExecArgs(host="local", argv=["df", "-h"], timeout=60))
    assert result["status"] == "timeout" and seen["timeout"] == 1   # não executou de novo
