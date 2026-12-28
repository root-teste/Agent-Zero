"""OSINT (fontes públicas), sentinela (arquivos e lab), correções guiadas e diagnóstico."""
import json

import pytest

from core.guard import command_policy as cp
from core import database, migrations, models, sentinel
from core.session import delegate, session_agent
from core.ops import diagnostics
from core.lab import lab_tools
from core.recon import osint
from sqlalchemy import text


@pytest.fixture
def db():
    models.Base.metadata.drop_all(database.engine)
    with database.engine.begin() as conn:
        conn.execute(text("DROP TABLE IF EXISTS knowledge_fts"))
    migrations.initialize_schema(database.engine)
    with database.SessionLocal() as session:
        yield session


@pytest.fixture
def state(tmp_path, monkeypatch):
    monkeypatch.setenv("AGENT_ZERO_DATA_DIR", str(tmp_path / "data"))
    return tmp_path


# ---------------------------------------------------------------------------
# OSINT
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("value,expected", [
    ("Exemplo.COM.br", "exemplo.com.br"), ("https://www.exemplo.com/caminho?x=1", "exemplo.com"),
    ("contato@exemplo.org", "exemplo.org"), ("exemplo.com:8443", "exemplo.com"),
])
def test_domain_normalizes(value, expected):
    assert osint.domain(value) == expected


@pytest.mark.parametrize("bad", ["localhost", "servidor.casa", "nas.local", "10.20.0.90", "a b.com", "x", "",
                                 "exemplo", "-a.com", "evil.com; rm -rf /"])
def test_domain_rejects_internal_and_malformed(bad):
    with pytest.raises(osint.OsintError):
        osint.domain(bad)


@pytest.mark.parametrize("bad", ["10.20.0.90", "10.0.0.1", "127.0.0.1", "100.64.0.5", "169.254.1.1", "::1", "abc"])
def test_public_ip_rejects_private(bad):
    with pytest.raises(osint.OsintError):
        osint.public_ip(bad)


def test_get_only_talks_to_listed_sources():
    for url in ("https://evil.example/x", "http://rdap.org/domain/a.com", "https://rdap.org.evil.com/x",
                "https://10.20.0.90/x"):
        with pytest.raises(osint.OsintError):
            osint._get(url)


def test_dns_posture_findings(monkeypatch):
    answers = {("exemplo.com", "MX"): ["10 mail.exemplo.com."], ("exemplo.com", "TXT"): ["v=spf1 +all"],
               ("exemplo.com", "A"): ["203.0.113.10"]}
    monkeypatch.setattr(osint, "_doh", lambda name, rtype: answers.get((name, rtype), []))
    r = osint.dns_records("exemplo.com")
    assert r["records"]["A"] == ["203.0.113.10"] and r["source"] and r["fetched_at"].endswith("Z")
    assert len(r["findings"]) == 3          # SPF +all, sem DMARC, sem CAA
    monkeypatch.setattr(osint, "_doh", lambda name, rtype: {"TXT": ["v=DMARC1; p=reject"]}.get(rtype, [])
                        if name.startswith("_dmarc") else {"MX": ["10 m."], "TXT": ["v=spf1 -all"], "CAA": ["0 issue x"]}.get(rtype, []))
    assert osint.dns_records("exemplo.com")["findings"] == []


def test_certs_extracts_subdomains(monkeypatch):
    rows = [{"issuer_name": "C=US, O=Let's Encrypt, CN=R3", "name_value": "*.exemplo.com\nvpn.exemplo.com",
             "not_before": "2026-10-01T00:00:00"},
            {"issuer_name": "O=Let's Encrypt", "name_value": "www.exemplo.com\noutro.org", "not_before": "2025-01-01T00:00:00"}]
    monkeypatch.setattr(osint, "_json", lambda url, **k: (rows, url))
    r = osint.certs("exemplo.com")
    assert [n["name"] for n in r["names"]] == ["exemplo.com", "vpn.exemplo.com", "www.exemplo.com"]
    assert r["interesting"] == ["vpn.exemplo.com"] and r["issuers"] == {"Let's Encrypt": 2}


def test_exposure_flags_sensitive_ports(monkeypatch):
    monkeypatch.setattr(osint, "_json", lambda url, **k: ({"ports": [22, 443, 3389], "vulns": ["CVE-2024-1"],
                                                          "hostnames": ["a.exemplo.com"], "cpes": [], "tags": []}, url))
    monkeypatch.setattr(osint.socket, "gethostbyaddr", lambda ip: ("a.exemplo.com", [], [ip]))
    r = osint.exposure("8.8.8.8")
    assert r["seen"] and len(r["findings"]) == 2 and "3389" in r["findings"][0]
    monkeypatch.setattr(osint, "_json", lambda url, **k: (None, url))
    assert osint.exposure("8.8.8.8")["seen"] is False


def test_dossier_saves_sources_and_survives_a_failing_source(state, monkeypatch):
    monkeypatch.setattr(osint, "dns_records", lambda d: {"target": d, "records": {"A": ["203.0.113.10"]},
                                                         "findings": ["sem DMARC"], "source": "DoH", "url": "u",
                                                         "fetched_at": "t"})
    monkeypatch.setattr(osint, "whois", lambda t: {"target": t, "found": True, "events": {"registration": "2020-01-01"},
                                                   "findings": [], "source": "RDAP", "url": "u", "fetched_at": "t"})

    def broken(d):
        raise osint.OsintError("Fonte indisponível agora (Timeout).")
    monkeypatch.setattr(osint, "certs", broken)
    monkeypatch.setattr(osint, "wayback", lambda d: {"target": d, "archived": True, "source": "IA", "url": "u", "fetched_at": "t"})
    monkeypatch.setattr(osint, "http_profile", lambda u: {"target": u, "findings": ["sem HSTS"], "source": "site",
                                                          "url": u, "fetched_at": "t"})
    monkeypatch.setattr(osint, "exposure", lambda ip: {"target": ip, "seen": True, "ports": [443], "vulns": [],
                                                       "findings": [], "source": "Shodan", "url": "u", "fetched_at": "t"})
    said = []
    out = osint.dossier("https://www.exemplo.com.br/x", progress=said.append)
    assert out["target"] == "exemplo.com.br" and out["sources_failed"] == ["certificados"]
    assert out["findings"] == ["[dns] sem DMARC", "[site] sem HSTS"] and out["exposed"][0]["ip"] == "203.0.113.10"
    assert out["saved_to"].endswith(".md") and "exemplo.com.br-" in out["saved_to"]
    body = open(out["saved_to"], encoding="utf-8").read()
    assert "# Dossiê OSINT — exemplo.com.br" in body and "Fonte: RDAP" in body and "sem DMARC" in body
    listed = osint.cases()["cases"]
    assert len(listed) == 1 and "exemplo.com.br" in osint.case_read(listed[0]["file"])["text"]
    with pytest.raises(osint.OsintError):
        osint.case_read("../../segredo.md")
    assert any("dns" in line for line in said)


def test_osint_gate_asks_once_and_delegation_never_gets_it(db, monkeypatch):
    from core.llm import local_model
    replies = iter([json.dumps({"tool": "osint.dns", "args": {"target": "exemplo.com"}}),
                    json.dumps({"tool": "osint.whois", "args": {"target": "exemplo.com"}}),
                    json.dumps({"answer": "ok"})])
    monkeypatch.setattr(local_model, "chat", lambda *a, **k: (next(replies), "fake"))
    asked = []
    s = session_agent.Session(confirm=lambda r: asked.append(r["kind"]) or True)
    for name in ("osint.dns", "osint.whois"):
        s.tools[name].handler = lambda sess, a: {"target": a.target}
    assert s.ask("investigue exemplo.com") == "ok"
    assert asked == ["osint_unlock"] and s.osint_unlocked
    assert not any(n.startswith(("osint.", "watch.")) or n == "node.fix" for n in delegate._tools())
    denied = session_agent.Session(confirm=lambda r: False)
    assert denied._authorize(denied.tools["osint.dns"], session_agent.TargetArg(target="exemplo.com")) == (False, "osint")


# ---------------------------------------------------------------------------
# Sentinela: arquivos
# ---------------------------------------------------------------------------
def test_waits_for_a_specific_file_then_summarizes_once(state, monkeypatch):
    from core.llm import local_model
    monkeypatch.setattr(local_model, "chat", lambda *a, **k: ("O relatório diz que o backup falhou no dia 15.", "fake"))
    out = sentinel.add_watch("relatorio.txt", "summarize", note="relatório do backup")
    assert out["once"] and out["watching"].endswith("relatorio.txt")
    assert sentinel.check_files() == []                              # ainda não chegou
    target = sentinel.inbox() / "relatorio.txt"
    target.write_text("Backup de 15/11 falhou: disco cheio. senha=abc123SECRETA", encoding="utf-8")
    assert sentinel.check_files() == []                              # 1º ciclo: espera estabilizar
    fired = sentinel.check_files()
    assert len(fired) == 1 and fired[0]["kind"] == "file" and "relatorio.txt" in fired[0]["title"]
    assert "backup falhou" in fired[0]["body"] and "relatório do backup" in fired[0]["body"]
    assert sentinel.list_watches() == []                             # espera única: sai da lista
    assert sentinel.alerts()[-1]["id"] == fired[0]["id"]


def test_folder_watch_ignores_existing_and_fires_on_new_or_changed(state, monkeypatch):
    from core.llm import local_model
    monkeypatch.setattr(local_model, "chat", lambda *a, **k: ("resumo", "fake"))
    (sentinel.inbox() / "antigo.txt").write_text("já estava aqui", encoding="utf-8")
    (sentinel.inbox() / "secrets.txt").write_text("senha", encoding="utf-8")
    sentinel.add_watch("", "notify")
    assert sentinel.check_files() == [] and sentinel.check_files() == []
    (sentinel.inbox() / "novo.md").write_text("chegou agora", encoding="utf-8")
    (sentinel.inbox() / "foto.png").write_bytes(b"\x89PNG")
    sentinel.check_files()
    fired = sentinel.check_files()
    assert sorted(a["title"] for a in fired) == ["Arquivo chegou: foto.png", "Arquivo chegou: novo.md"]
    assert "Não é um arquivo de texto" in next(a["body"] for a in fired if "foto" in a["title"])
    assert len(sentinel.list_watches()) == 1 and sentinel.check_files() == []
    assert sentinel.cancel_watch(sentinel.list_watches()[0]["id"]) == {"cancelled": 1}


def test_watch_refuses_folders_outside_allowed_roots(state, tmp_path):
    from core.toolbox import file_tools
    outside = tmp_path / "fora"
    outside.mkdir()
    with pytest.raises(file_tools.FileBlocked):
        sentinel.add_watch(str(outside))
    with pytest.raises(file_tools.FileBlocked):
        sentinel.add_watch(r"C:\Windows\System32\novo.txt")


# ---------------------------------------------------------------------------
# Sentinela: linha de base e mudanças
# ---------------------------------------------------------------------------
def test_diff_reports_what_changed():
    old = {"reachable": True, "failed_units": ["a.service"], "containers_down": [], "disks_over": [],
           "exposed": {"22": "sshd"}, "ssh_failed_ips": [], "sshd": {"PermitRootLogin": "no"}, "security_updates": 0}
    new = {"reachable": True, "failed_units": ["b.service"], "containers_down": ["grafana"], "disks_over": ["/"],
           "exposed": {"22": "sshd", "4444": "nc"}, "ssh_failed_ips": ["203.0.113.5"],
           "sshd": {"PermitRootLogin": "yes"}, "security_updates": 30}
    found = sentinel.diff(old, new)
    texts = [t for _, t in found]
    assert "porta NOVA exposta: 4444 (nc)" in texts and ("crit", "porta NOVA exposta: 4444 (nc)") in found
    assert "container parou: grafana" in texts and "serviço com falha: b.service" in texts
    assert "serviço voltou ao normal: a.service" in texts and "IP novo errando login no SSH: 203.0.113.5" in texts
    assert any("configuração do SSH mudou" in t for t in texts) and any("disco / passou" in t for t in texts)
    assert sentinel.diff(old, {"reachable": False}) == [("crit", "ficou inalcançável")]
    assert sentinel.diff(old, dict(old)) == []
    # ciclo só de saúde (sem auditoria) não acusa "porta fechada"
    assert sentinel.diff(old, {"reachable": True, "failed_units": ["a.service"], "containers_down": [], "disks_over": []}) == []


def test_check_lab_creates_baseline_then_alerts_only_changes(db, state, monkeypatch):
    db.add(models.Node(id="vm-sv1", name="VM", os_family="linux", address="10.20.0.109", ssh_target="root@10.20.0.109"))
    db.commit()
    health = {"reachable": True, "failed_units": [], "containers_down": [], "disks": [], "memory": {}, "alerts": []}
    audit = {"reachable": True, "listening": [{"port": 22, "process": "sshd", "exposed": True}],
             "ssh_failed_by_ip": {}, "sshd": {}, "security_updates": 0}
    monkeypatch.setattr(lab_tools, "health", lambda host: dict(health))
    monkeypatch.setattr(lab_tools, "audit", lambda host: dict(audit))
    first = sentinel.check_lab()
    assert first["baseline_created"] == ["vm-sv1"] and first["quiet"]
    assert sentinel.check_lab()["quiet"] and len(sentinel.alerts()) == 1        # só o "linha de base criada"
    health["containers_down"] = [{"name": "grafana", "status": "Exited"}]
    audit["listening"].append({"port": 4444, "process": "nc", "exposed": True})
    out = sentinel.check_lab()
    assert out["changes"]["vm-sv1"] == ["container parou: grafana", "porta NOVA exposta: 4444 (nc)"]
    last = sentinel.alerts()[-1]
    assert last["severity"] == "crit" and last["host"] == "vm-sv1" and "(+1)" in last["title"]
    assert sentinel.check_lab()["quiet"]                                        # mudança vira a nova base
    assert sentinel.baseline("vm-sv1")["exposed"] == {"22": "sshd", "4444": "nc"}


def test_baseline_rejects_path_traversal_and_unknown_hosts(db, state):
    outside = state / "segredo.json"
    outside.write_text(json.dumps({"token": "nao-vazar"}), encoding="utf-8")
    baseline_dir = sentinel.home() / "baseline"
    baseline_dir.mkdir(parents=True, exist_ok=True)
    # Tenta sair da pasta baseline/ com host livre vindo do modelo.
    result = sentinel.baseline("../../segredo")
    assert result["baseline"] is None
    assert "nao-vazar" not in json.dumps(result)

    db.add(models.Node(id="vm-sv1", name="VM", os_family="linux", address="10.20.0.109"))
    db.commit()
    path = baseline_dir / "vm-sv1.json"
    path.write_text(json.dumps({"host": "vm-sv1", "ok": True}), encoding="utf-8")
    assert sentinel.baseline("10.20.0.109")["ok"] is True


def test_runner_follows_when_another_sentinel_is_alive(state, monkeypatch):
    import os
    import time
    sentinel._save(sentinel.home() / "heartbeat.json", {"pid": os.getpid() + 1, "at": time.time(), "lab": True})
    assert sentinel.alive()["pid"] == os.getpid() + 1
    sentinel._save(sentinel.home() / "heartbeat.json", {"pid": 1, "at": time.time() - 3600})
    assert sentinel.alive() is None


# ---------------------------------------------------------------------------
# Correções guiadas e diagnóstico
# ---------------------------------------------------------------------------
def test_fix_plans_are_fixed_and_validated():
    plan = lab_tools.fix_plan("vm-sv1", "ssh-keys-only")
    assert plan["steps"][0][0] == "cp" and ["sshd", "-t"] in plan["steps"] and plan["steps"][-1] == ["systemctl", "reload", "ssh"]
    assert plan["steps"].index(["sshd", "-t"]) < len(plan["steps"]) - 1          # valida antes de recarregar
    assert lab_tools.fix_plan("vm-sv1", "restart", "nginx.service")["steps"][0] == ["systemctl", "restart", "nginx.service"]
    for bad in (("restart", ""), ("restart", "nginx; reboot"), ("formatar", ""), ("reset-failed", "a b")):
        with pytest.raises(lab_tools.LabToolError):
            lab_tools.fix_plan("vm-sv1", *bad)
    assert session_agent.build_tools()["node.fix"].risk == cp.DESTRUCTIVE


def test_fix_stops_at_first_failing_step(monkeypatch):
    ran = []

    def execute(host, argv, **kwargs):
        ran.append(argv)
        return {"ok": argv[0] != "sshd", "status": "done" if argv[0] != "sshd" else "failed", "stderr": "bad config"}
    monkeypatch.setattr(lab_tools.node_router, "execute", execute)
    out = lab_tools.fix("vm-sv1", "ssh-keys-only")
    assert out["completed"] is False and ran[-1] == ["sshd", "-t"]
    assert ["systemctl", "reload", "ssh"] not in ran and out["steps"][-1]["stderr"] == "bad config"


def test_diagnostics_reports_broken_and_optional(db, state, monkeypatch):
    monkeypatch.setattr(diagnostics, "_http", lambda url, timeout=2.5: None)
    monkeypatch.setattr(diagnostics, "_port", lambda port, host="127.0.0.1": False)

    class Boom:
        trust_env = False

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def get(self, *a, **k):
            raise diagnostics.requests.ConnectionError()
    monkeypatch.setattr(diagnostics.requests, "Session", Boom)
    report = diagnostics.run()
    assert not report["ok"] and "Modelo local (Ollama)" in report["broken"]
    assert "Sentinela (arquivos e lab)" in report["optional_off"]
    assert all(c["fix"] for c in report["checks"] if not c["ok"])
    assert all("=" not in c["detail"] or "definida" not in c["detail"] for c in report["checks"])


def test_request_that_needs_an_action_is_challenged_when_no_tool_ran(db, monkeypatch):
    from core.llm import local_model
    replies = iter([json.dumps({"answer": "Pronto, anotado."}),
                    json.dumps({"tool": "memory.remember", "args": {"text": "O backup roda todo dia às 3h."}}),
                    json.dumps({"answer": "Guardei: o backup roda às 3h."})])
    monkeypatch.setattr(local_model, "chat", lambda *a, **k: (next(replies), "fake"))
    events = []
    s = session_agent.Session(confirm=lambda r: True, on_event=lambda k, d: events.append(k))
    assert s.ask("lembre que o backup roda às 3h") == "Guardei: o backup roda às 3h."
    assert events.count("challenge") == 1 and "tool" in events
    claim = session_agent.unbacked_claim
    assert claim("lembre que o backup roda às 3h", {"memory.remember"}) is None
    assert claim("espere o arquivo relatorio.txt chegar", set()) and claim("aguarde o relatorio.pdf", {"watch.file"}) is None
    assert claim("investigue o domínio exemplo.com", set()) is None          # "foi salvo em..." não dispara
    assert claim("o que você lembra sobre o AdGuard?", set()) is None
    assert claim("como está o disco?", set()) is None


def test_external_programs_start_without_a_console_window():
    import os
    import subprocess
    import core  # noqa: F401
    if os.name != "nt":
        pytest.skip("só no Windows")
    assert getattr(subprocess.Popen, "_az_quiet", False)
    seen = {}
    original = subprocess.Popen.__mro__[1].__init__

    def spy(self, *args, **kwargs):
        seen.update(kwargs)
        raise OSError("não executar de verdade")
    subprocess.Popen.__mro__[1].__init__ = spy
    try:
        with pytest.raises(OSError):
            subprocess.Popen(["ssh", "-V"])
    finally:
        subprocess.Popen.__mro__[1].__init__ = original
    assert seen["creationflags"] & 0x08000000


def test_web_chat_tools_use_the_session_agent(db, monkeypatch):
    """O chat web/painel com ferramentas passa pelo agente da sessão (aparelhos do lab), não pelo laço antigo."""
    from fastapi.testclient import TestClient
    from core.llm import local_model
    from core.config import settings
    from core.main import app
    monkeypatch.setenv("AZ_CHAT_ENGINE", "session")
    monkeypatch.setattr(settings, "LOCAL_MODEL_ENABLED", True, raising=False)
    replies = iter([json.dumps({"tool": "node.health", "args": {"host": "vm-sv1"}}),
                    json.dumps({"tool": "node.exec", "args": {"host": "vm-sv1", "argv": ["docker", "restart", "x"]}}),
                    json.dumps({"answer": "O container old está parado; proponho: docker start old."})])
    monkeypatch.setattr(local_model, "chat", lambda *a, **k: (next(replies), "fake"))
    monkeypatch.setattr(lab_tools, "health", lambda host: {"host": host, "reachable": True,
                                                           "containers_down": [{"name": "old", "status": "Exited"}]})
    ran = []
    monkeypatch.setattr(session_agent, "_node_exec", lambda s, a: ran.append(a.argv) or {"status": "done"})
    client = TestClient(app)
    headers = {"x-api-key": settings.API_KEY}
    conv = client.post("/chat/conversations", json={"title": "painel"}, headers=headers).json()
    r = client.post(f"/chat/conversations/{conv['id']}/messages", headers=headers,
                    json={"content": "liste os containers parados na VM 102", "use_tools": True})
    assert r.status_code == 200, r.text
    body = json.dumps(r.json(), ensure_ascii=False)
    assert "docker start old" in body and "Aguardando sua aprovação" in body and "vm-sv1: $ docker restart x" in body
    assert "Consulta local: node.health" in body and ran == []          # nada executou no turno

    # o cartão: lista, aprova (executa exatamente aquilo, uma vez), registra na conversa
    tasks = client.get(f"/agent-tasks?conversation_id={conv['id']}", headers=headers).json()
    assert len(tasks) == 1 and tasks[0]["status"] == "proposed" and tasks[0]["risk"] == "change"
    assert tasks[0]["arguments"] == {"host": "vm-sv1", "argv": ["docker", "restart", "x"], "timeout": 60}
    done = client.post(f"/agent-tasks/{tasks[0]['id']}/approve", headers=headers).json()
    assert done["status"] == "done" and ran == [["docker", "restart", "x"]]
    assert client.post(f"/agent-tasks/{tasks[0]['id']}/approve", headers=headers).status_code == 409
    assert ran == [["docker", "restart", "x"]]                            # segunda aprovação não repete
    history = client.get(f"/chat/conversations/{conv['id']}", headers=headers).json()["messages"]
    assert "Ação aprovada por você e executada" in history[-1]["content"]


def _proposed(db, tool, args, risk="change", hours_ago=0):
    from datetime import timedelta
    from core.session import agent_tasks
    from core.clock import utc_now
    conv = models.Conversation(title="painel")
    db.add(conv)
    db.commit()
    task = agent_tasks.propose_action(db, conv.id, tool, args, risk)
    if hours_ago:
        task.created_at = utc_now() - timedelta(hours=hours_ago)
        db.commit()
    return task


def test_panel_proposal_is_deduplicated_and_rejectable(db):
    from core.session import agent_tasks
    first = _proposed(db, "node.exec", {"host": "vm-sv1", "argv": ["systemctl", "restart", "nginx"], "timeout": 60})
    again = agent_tasks.propose_action(db, first.conversation_id, "node.exec",
                                       {"host": "vm-sv1", "argv": ["systemctl", "restart", "nginx"], "timeout": 60}, "change")
    assert again.id == first.id and first.title == "vm-sv1: $ systemctl restart nginx"
    assert agent_tasks.reject(db, first.id).status == "rejected"
    with pytest.raises(agent_tasks.TaskConflict):
        agent_tasks.approve(db, first.id)


def test_panel_fix_proposal_shows_every_step(db):
    task = _proposed(db, "node.fix", {"host": "vm-sv1", "playbook": "ssh-keys-only", "target": ""}, "destructive")
    assert task.title.startswith("vm-sv1: SSH só com chave") and "sshd -t" in task.reason and task.risk == "destructive"


def test_old_proposal_expires_instead_of_running(db, monkeypatch):
    from core.session import agent_tasks
    ran = []
    monkeypatch.setattr(session_agent, "_node_exec", lambda s, a: ran.append(a.argv) or {"status": "done"})
    task = _proposed(db, "node.exec", {"host": "vm-sv1", "argv": ["reboot"], "timeout": 60}, "destructive", hours_ago=13)
    out = agent_tasks.approve(db, task.id)
    assert out.status == "expired" and ran == []


def test_old_plain_proposal_also_expires_instead_of_running(db, monkeypatch):
    from datetime import timedelta
    from core.session import agent_tasks
    from core.toolbox import tools
    from core.clock import utc_now
    ran = []
    monkeypatch.setattr(tools, "run", lambda tool_id, args: ran.append(tool_id) or {"ok": True})
    task = agent_tasks.propose(db, None, "backup.create", "cópia antiga")
    task.created_at = utc_now() - timedelta(hours=13)
    db.commit()
    out = agent_tasks.approve(db, task.id)
    assert out.status == "expired" and ran == []
    with pytest.raises(agent_tasks.TaskConflict):
        agent_tasks.approve(db, task.id)


@pytest.mark.parametrize("tool,args", [
    ("node.exec", {"host": "vm-sv1", "argv": "rm -rf /", "timeout": 60}),     # fora do esquema
    ("node.exec", {"host": "vm-sv1", "argv": [""], "timeout": 60}),            # política: negado
    ("input.click", {"x": 1, "y": 1}),                                        # não aprovável pelo painel
    ("osint.dns", {"target": "exemplo.com"}),
])
def test_approval_revalidates_and_never_runs_invalid_actions(db, monkeypatch, tool, args):
    from core.session import agent_tasks
    ran = []
    monkeypatch.setattr(session_agent, "_node_exec", lambda s, a: ran.append(a.argv) or {"status": "done"})
    out = agent_tasks.approve(db, _proposed(db, tool, args).id)
    assert out.status == "uncertain" and ran == [] and "Verifique" in out.result["erro"]


def test_failed_action_is_reported_as_failed(db, monkeypatch):
    from core.session import agent_tasks
    monkeypatch.setattr(session_agent, "_node_exec",
                        lambda s, a: {"ok": False, "status": "failed", "exit_code": 1, "stderr": "Unit nginx not found"})
    out = agent_tasks.approve(db, _proposed(db, "node.exec", {"host": "vm-sv1", "argv": ["systemctl", "restart", "nginx"],
                                                             "timeout": 60}).id)
    assert out.status == "failed" and out.result["stderr"] == "Unit nginx not found"

