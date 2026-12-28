"""az chat — conversa contínua com o Agente Zero no terminal.

  python -m cli.chat            (ou ./scripts/linux/iniciar-chat.sh no Linux, .\\scripts\\windows\\Iniciar-Chat.ps1 no Windows)

A conversa dura até você sair (/sair, Ctrl+D) ou fechar a janela. Durante a conversa o agente
consulta, roda comandos nos aparelhos, chama agentes do Paperclip, faz requisições e vê/controla a tela.
Ao sair, mostra quanto a conversa custaria guardada na memória e pergunta se compacta.
Conversas fechadas à força são oferecidas para compactar na próxima abertura.
"""
from __future__ import annotations

import json
import os
import sys

from rich.console import Console
from rich.markup import escape
from rich.panel import Panel
from rich.prompt import Confirm, Prompt
from rich.table import Table

from core.llm import cloud_model
from core import database, migrations, sentinel
from core.ops import diagnostics
from core.brain import knowledge
from core.lab import lab_tools, node_router, nodes
from core.recon import osint
from core.session import session_agent

console = Console()
HELP = """[bold]Comandos[/bold]
  /nuvem  /local      alterna o modelo (nuvem = Gemini via 9Router; o contexto sai da máquina)
  /liberar            mudanças (risco change) sem perguntar; destrutivo continua perguntando
  /liberar tudo       NADA pergunta nesta sessão, nem destrutivo (rm, stop, shutdown...)
  /travar             tudo volta a pedir confirmação
  /detalhe            liga/desliga a saída dos comandos e o resumo dos resultados na tela
  /tela               libera o controle de mouse/teclado nesta sessão (mouse num canto = parar)
  /nos                aparelhos e se estão online      /rota <host>  rotas possíveis p/ um aparelho
  /vigiar [lab]       acorda o sentinela: espera arquivos; com 'lab' também vigia os aparelhos e avisa mudanças
  /aguardar [caminho] espera um arquivo (vazio = caixa de entrada); eu leio, resumo e aviso quando chegar
  /alertas            alertas recentes      /mudancas  o que mudou no lab desde a última verificação
  /osint [alvo]       libera consultas a fontes públicas nesta sessão; com alvo, faz o dossiê do domínio/IP
  /diagnostico        confere se cada peça do Agente Zero está no ar
  /saude [host]       saúde do lab inteiro (ou de um aparelho) direto, sem passar pelo modelo
  /ferramentas        lista o que o agente consegue fazer
  /inscrever <id>     gera código p/ o daemon az-node de um aparelho
  /memoria            custo da memória      /compactar  compacta esta conversa agora
  /memoria revisar    itens nunca usados, com origem e idade      /esquecer <id...> | arquivo <nome>
  /ajuda  /sair"""

RISK_STYLE = {"read": "green", "change": "yellow", "destructive": "bold red", "gui": "magenta", "osint": "blue"}
SEVERITY_STYLE = {"info": "cyan", "warn": "yellow", "crit": "bold red"}
_runner = [None]      # sentinela desta janela


def _on_alert(alert: dict) -> None:
    """Chamado pela thread do sentinela: mostra o alerta na hora, mesmo no meio de uma espera."""
    style = SEVERITY_STYLE.get(alert.get("severity"), "cyan")
    console.print()
    console.print(Panel(escape(alert.get("body") or ""), border_style=style,
                        title=f"\a🔔 {escape(alert.get('title', ''))}  [dim]{alert.get('when', '')[11:16]}Z[/dim]"))


def _wake(lab: bool | None = None) -> sentinel.Runner:
    runner = _runner[0]
    if runner is None:
        runner = _runner[0] = sentinel.Runner(on_alert=_on_alert, lab=bool(lab)).start()
    elif lab is not None:
        runner.lab = lab
    return runner
_spinner = [None]  # status ativo; pausado durante perguntas


def _confirm(request: dict) -> bool:
    status = _spinner[0]
    if status is not None:
        status.stop()
    try:
        return _ask_confirm(request)
    finally:
        if status is not None:
            status.start()


def _ask_confirm(request: dict) -> bool:
    risk = request.get("risk", "change")
    style = RISK_STYLE.get(risk, "yellow")
    if request.get("kind") == "gui_unlock":
        body = ("O agente quer [bold]controlar mouse e teclado[/bold] (primeira ação: "
                f"{request.get('tool')} {json.dumps(request.get('args'), ensure_ascii=False)}).\n"
                "Liberar até fechar esta janela? Para parar a qualquer momento: leve o mouse a um CANTO da tela "
                "ou Ctrl+C.")
    elif request.get("kind") == "osint_unlock":
        body = ("O agente quer consultar [bold]fontes públicas na internet[/bold] (primeira: "
                f"{request.get('tool')} {json.dumps(request.get('args'), ensure_ascii=False)[:200]}).\n"
                "O alvo da consulta fica visível para Cloudflare DNS, RDAP, crt.sh, Shodan InternetDB, Internet "
                "Archive e, em osint.site/fetch, para o próprio site. Pesquisas na web também vão para os "
                "buscadores e para as páginas lidas; as de pessoas, para as fontes do caso. Liberar até fechar esta janela?")
    elif request.get("tool") == "node.fix":
        plan = request.get("plan") or {}
        steps = "\n".join(f"  $ {' '.join(s)}" for s in plan.get("steps", []))
        body = (f"[bold]{request.get('args', {}).get('host')}[/bold] — {plan.get('title', '?')}\n{steps}\n"
                f"[yellow]{plan.get('warning', '')}[/yellow]")
    else:
        args = request.get("args", {})
        if request.get("tool") == "node.exec":
            route = request.get("route") or {}
            body = (f"[bold]{args.get('host')}[/bold] via {route.get('route', '?')}\n"
                    f"  $ {' '.join(args.get('argv', []))}\n[dim]{route.get('why', '')}[/dim]")
        else:
            body = f"{request.get('tool')} {json.dumps(args, ensure_ascii=False)[:600]}"
    console.print(Panel(body, title=f"aprovação — risco [{style}]{risk}[/{style}]", border_style=style))
    try:
        if risk != "change" or request.get("kind") in ("gui_unlock", "osint_unlock"):
            return Confirm.ask("Executar?", default=False)
        choice = Prompt.ask("Executar? [bold]s[/bold]im / [bold]n[/bold]ão / [bold]t[/bold]udo nesta sessão",
                            choices=["s", "n", "t", "y"], default="n", show_choices=False)
        if choice == "t":
            console.print("[yellow]Mudanças liberadas até fechar a janela (/travar desfaz). "
                          "Destrutivo continua perguntando.[/yellow]")
            return "session"
        return choice in ("s", "y")
    except (KeyboardInterrupt, EOFError):
        return False


_detail = [True]      # /detalhe: mostra saída ao vivo e resumo dos resultados
_lines = [0]          # linhas de saída já mostradas do comando atual
MAX_LIVE_LINES = 300


def _short(value, limit: int = 110) -> str:
    text = str(value).replace("\n", " ")
    return text if len(text) <= limit else text[:limit - 1] + "…"


def _show_result(tool: str, result, streamed: int) -> None:
    """Resumo legível do que a ferramenta devolveu (o que o agente está 'vendo')."""
    p = lambda text, style="dim": console.print(f"    [{style}]{escape(str(text))}[/{style}]", highlight=False)  # noqa: E731
    if not isinstance(result, (dict, list)):
        return p(f"⇠ {_short(result)}")
    if isinstance(result, dict) and (result.get("error") or result.get("available") is False):
        return p(f"✗ {_short(result.get('error') or 'indisponível')}", "red")
    if tool == "node.exec":
        if result.get("rejected"):
            return p("✗ não autorizado", "red")
        route = result.get("route")
        if isinstance(route, dict) and route.get("route") in ("unreachable", "bootstrap"):
            return p(f"✗ sem rota: {_short(route.get('why', ''))}", "red")
        status, code = result.get("status"), result.get("exit_code")
        style = "green" if status == "done" else "red"
        p(f"⇠ {status} (exit {code})" + ("" if streamed else " — sem saída"), style)
        if status != "done" and result.get("stderr"):
            p(f"  stderr: {_short(result['stderr'], 300)}", "red")
        return None
    rows = None
    if isinstance(result, list):
        rows = result
    else:
        for key in ("notes", "items", "nodes", "hosts", "entries", "assets", "results", "files_read"):
            if isinstance(result.get(key), list):
                rows = result[key]
                break
    if rows is None:
        return p(f"⇠ {_short(json.dumps(result, ensure_ascii=False, default=str), 300)}")
    p(f"⇠ {len(rows)} resultado(s)")
    for row in rows[:12]:
        if isinstance(row, dict):
            label = row.get("title") or row.get("id") or row.get("host") or row.get("name") or row.get("file") or row.get("text") or ""
            extra = row.get("address") or row.get("ip") or row.get("path") or row.get("state") or row.get("status") or ""
            p(f"  • {_short(label, 90)}" + (f"  [{_short(extra, 60)}]" if extra else ""))
        else:
            p(f"  • {_short(row)}")
    if len(rows) > 12:
        p(f"  … mais {len(rows) - 12}")
    return None


def _event(kind: str, data: dict) -> None:
    if kind == "tool":
        style = RISK_STYLE.get(data.get("risk"), "cyan")
        args = json.dumps(data.get("args", {}), ensure_ascii=False)
        console.print(f"  [{style}]→ {data['tool']}[/{style}] [dim]{args[:160]}[/dim]")
    elif kind == "denied":
        console.print(f"  [red]✗ {data['tool']} não autorizado[/red]")
    elif kind == "challenge":
        console.print("    [dim]· o modelo afirmou uma ação sem executá-la; cobrei a execução[/dim]")
    elif kind == "sentinel":
        _wake()
    elif kind == "repeat":
        console.print(f"    [dim]· {data['tool']} repetido com os mesmos argumentos — não executei de novo[/dim]")
    elif kind == "output":
        if _detail[0]:
            _lines[0] += 1
            if _lines[0] <= MAX_LIVE_LINES:
                console.print(f"    [dim]│[/dim] {escape(data.get('text', ''))}", highlight=False)
            elif _lines[0] == MAX_LIVE_LINES + 1:
                console.print("    [dim]│ … (saída longa; o restante foi omitido da tela)[/dim]")
    elif kind == "result":
        if _detail[0]:
            _show_result(data.get("tool", ""), data.get("result"), _lines[0])
        _lines[0] = 0
    elif kind == "progress":
        console.print(f"    [dim]· {data.get('text', '')}[/dim]", highlight=False)


def _show_cost(report: dict) -> None:
    t = Table(title="Memória de longo prazo", show_header=False)
    t.add_row("itens", str(report["items"]))
    t.add_row("em disco", f"{knowledge.human_bytes(report['disk_bytes'])} ({report['disk_measure']})")
    t.add_row("tokens se tudo fosse lido", f"~{report['tokens_est']}")
    t.add_row("custo por pergunta (recall)", f"até ~{report['recall_context_tokens']} tokens")
    if report.get("compression_ratio"):
        t.add_row("compressão", f"{report['compression_ratio']}x (conversa bruta → conhecimento)")
    p = report["projection"]
    t.add_row("projeção 30 dias", knowledge.human_bytes(p["30d_disk_bytes"]))
    t.add_row("projeção 1 ano", f"{knowledge.human_bytes(p['365d_disk_bytes'])} (~{p['365d_tokens_est']} tokens)")
    if report.get("archive_bytes"):
        t.add_row("arquivo frio (.gz)", knowledge.human_bytes(report["archive_bytes"]))
    console.print(t)


def _offer_compaction(session: session_agent.Session | None, conversation_id: int | None = None) -> None:
    try:
        with console.status("Compactando com o modelo local…"):
            if session is not None:
                plan = session.compaction_plan()
            else:
                with database.SessionLocal() as db:
                    plan = knowledge.plan_compaction(db, conversation_id)
    except Exception as exc:  # noqa: BLE001
        console.print(f"[yellow]Não consegui compactar agora ({type(exc).__name__}).[/yellow]")
        return
    if not plan or not plan.get("new"):
        console.print("[dim]Nada novo para guardar.[/dim]")
        return
    console.print(Panel(
        "\n".join(f"• ({i['kind']}) {i['text']}" for i in plan["items"] if not i["duplicate"])[:3000]
        + f"\n\n[bold]Custo:[/bold] {plan['raw_chars']:,} chars brutos (~{plan['raw_tokens']} tokens) → "
          f"{plan['compact_chars']:,} chars (~{plan['compact_tokens']} tokens), "
          f"+{knowledge.human_bytes(plan['disk_bytes_est'])} em disco"
          + (f", compressão {plan['compression_ratio']}x" if plan.get("compression_ratio") else "")
          + (f"; {plan['duplicates']} já conhecidos (reforçados)" if plan.get("duplicates") else ""),
        title="O que vou lembrar desta conversa"))
    try:
        keep = Confirm.ask("Guardar na memória?", default=True)
    except (KeyboardInterrupt, EOFError):
        keep = False
    if keep:
        out = session_agent.Session.commit(plan)
        console.print(f"[green]Guardado: {out['added']} itens.[/green]")
        _show_cost(out["cost"])
    else:
        session_agent.mark_skipped(plan["conversation_id"])


def _slash(session: session_agent.Session, line: str) -> bool:
    cmd, _, arg = line.partition(" ")
    arg = arg.strip()
    if cmd in ("/sair", "/exit", "/quit"):
        raise EOFError
    if cmd in ("/ajuda", "/help"):
        console.print(HELP)
    elif cmd == "/nuvem":
        if not cloud_model.configured():
            console.print("[yellow]Defina NINEROUTER_API_KEY no .env ou rode: python -m core.lab.lab_keys set NINEROUTER_API_KEY[/yellow]")
        else:
            session.mode = "cloud"
            console.print(f"[yellow]Modo NUVEM ({cloud_model.default_model()}): o contexto desta conversa sai da "
                          "máquina (segredos redigidos; screenshots nunca).[/yellow]")
    elif cmd == "/local":
        session.mode = "local"
        console.print("[green]Modo LOCAL (qwen3.5 na RTX).[/green]")
    elif cmd == "/liberar" and line.strip().lower().endswith("tudo"):
        session.changes_unlocked = True
        session.all_unlocked = True
        console.print(Panel("[bold]Nada mais pede confirmação nesta sessão[/bold], inclusive comandos destrutivos "
                            "(rm, docker rm, qm stop, shutdown...). O modelo local erra: confira a linha "
                            "'→ node.exec' de cada comando. [bold]/travar[/bold] desfaz; Ctrl+C interrompe o pedido.",
                            border_style="bold red", title="aprovação total"))
    elif cmd == "/liberar":
        session.changes_unlocked = True
        console.print("[yellow]Mudanças liberadas nesta sessão (destrutivo continua pedindo). "
                      "Para liberar também destrutivo: /liberar tudo[/yellow]")
    elif cmd == "/vigiar":
        lab = arg.lower().startswith("lab")
        runner = _wake(lab if lab else None)
        other = sentinel.alive()
        who = "outro processo já é o vigia; acompanho os alertas dele" if other and other.get("pid") != __import__("os").getpid() \
            else "esta janela é o vigia"
        console.print(f"[green]Sentinela acordado[/green] ({who}). Caixa de entrada: [bold]{sentinel.inbox()}[/bold]\n"
                      f"Arquivos: a cada {sentinel.FILE_POLL_SECONDS} s. Lab: "
                      + (f"a cada {sentinel.LAB_MINUTES} min, avisando só mudanças." if runner.lab
                         else "desligado (/vigiar lab liga)."))
    elif cmd == "/aguardar":
        _wake()
        try:
            out = sentinel.add_watch(arg, "summarize")
            console.print(f"[green]Esperando[/green] {out['watching']} "
                          f"({'uma vez' if out['once'] else 'tudo que chegar'}). Aviso aqui quando chegar.")
        except ValueError as exc:
            console.print(f"[red]{exc}[/red]")
    elif cmd == "/alertas":
        rows = sentinel.alerts(limit=15)
        if not rows:
            console.print("[dim]Nenhum alerta ainda.[/dim]")
        for a in rows:
            style = SEVERITY_STYLE.get(a.get("severity"), "cyan")
            console.print(f"[{style}]#{a['id']} {a['when'][:16].replace('T', ' ')} {escape(a['title'])}[/{style}]")
            if a.get("body"):
                console.print("    " + escape(a["body"][:400]).replace("\n", "\n    "), highlight=False)
        watches = sentinel.list_watches()
        if watches:
            console.print("[dim]Esperando: " + "; ".join(f"{w['id']} → {os.path.join(w['folder'], w['pattern'])}" for w in watches) + "[/dim]")
    elif cmd in ("/mudancas", "/mudanças"):
        with console.status("comparando com a linha de base…"):
            out = sentinel.check_lab(with_audit=True)
        if out["baseline_created"]:
            console.print(f"[cyan]Linha de base criada para: {', '.join(out['baseline_created'])}.[/cyan]")
        if out["quiet"] and not out["baseline_created"]:
            console.print("[green]Nada mudou desde a última verificação.[/green]")
        for host, items in out["changes"].items():
            console.print(f"[yellow]{host}[/yellow]")
            for item in items:
                console.print(f"  • {escape(item)}", highlight=False)
    elif cmd == "/osint":
        session.osint_unlocked = True
        if not arg:
            console.print("[blue]OSINT liberado nesta sessão.[/blue] Fontes: DNS (Cloudflare), RDAP, crt.sh, Shodan "
                          "InternetDB, Internet Archive, Wikipédia e leitura direta de páginas. Alvos: domínio, IP "
                          f"público, URL. Dossiês ficam em {osint.cases_directory()}")
        else:
            try:
                with console.status("reunindo fontes públicas…") as status:
                    out = osint.dossier(arg, progress=lambda t: status.update(t))
            except ValueError as exc:
                console.print(f"[red]{exc}[/red]")
                return True
            t = Table(title=f"Dossiê — {out['target']}", show_header=False)
            for key in ("ips", "mail", "registration", "subdomains_total", "subdomains_interesting", "exposed"):
                if out.get(key):
                    t.add_row(key, escape(json.dumps(out[key], ensure_ascii=False)[:300]))
            console.print(t)
            for f in out["findings"] or ["nada que exija atenção nas fontes consultadas"]:
                console.print(f"  [yellow]•[/yellow] {escape(f)}", highlight=False)
            if out["sources_failed"]:
                console.print(f"[dim]Fontes fora do ar agora: {', '.join(out['sources_failed'])}[/dim]")
            console.print(f"[dim]Salvo com as fontes em {out['saved_to']}[/dim]")
    elif cmd in ("/diagnostico", "/diagnóstico"):
        with console.status("conferindo as peças…"):
            report = diagnostics.run()
        t = Table(title="Diagnóstico do Agente Zero")
        for col in ("peça", "estado", "detalhe", "como resolver"):
            t.add_column(col)
        for c in report["checks"]:
            state = "[green]ok[/green]" if c["ok"] else ("[red]PARADO[/red]" if c["needed"] else "[yellow]desligado[/yellow]")
            t.add_row(c["name"], state, escape(c["detail"]), escape(c["fix"]))
        console.print(t)
    elif cmd in ("/saude", "/saúde"):
        with console.status("verificando os aparelhos…"):
            if arg:
                reports = [lab_tools.health(arg)]
            else:
                swept = lab_tools.sweep()
                reports = swept["hosts"]
        t = Table(title="Saúde do lab")
        for col in ("aparelho", "estado", "pior disco", "memória", "containers", "atenção"):
            t.add_column(col)
        for r in reports:
            if "state" not in r:      # relatório completo de um aparelho só
                worst = r["disks"][0] if r.get("disks") else None
                r = {"host": r["host"], "state": ("ok" if r.get("ok") else "atenção") if r.get("reachable")
                     else "inalcançável", "worst_disk": f"{worst['mount']} {worst['pct']}%" if worst else None,
                     "memory_pct": (r.get("memory") or {}).get("used_pct"), "containers": r.get("containers_total"),
                     "alerts": r.get("alerts") or [r.get("why", "")]}
            color = {"ok": "green", "atenção": "yellow"}.get(r["state"], "red")
            mem = f"{r['memory_pct']}%" if r.get("memory_pct") is not None else "-"
            t.add_row(r["host"], f"[{color}]{r['state']}[/{color}]", r.get("worst_disk") or "-", mem,
                      str(r.get("containers") if r.get("containers") is not None else "-"),
                      "; ".join(r.get("alerts") or []) or "-")
        console.print(t)
        if not arg and swept["without_route"]:
            console.print(f"[dim]Sem rota (não verificados): {', '.join(swept['without_route'])}[/dim]")
    elif cmd == "/ferramentas":
        groups: dict[str, list[str]] = {}
        for name, tool in session.tools.items():
            if name.startswith("core."):
                groups.setdefault("core (leituras do núcleo)", []).append(name[5:])
                continue
            risk = tool.risk if isinstance(tool.risk, str) else "depende do comando"
            groups.setdefault(name.split(".")[0], []).append(f"[bold]{name}[/bold] [dim]({risk})[/dim] {tool.description}")
        for group, items in groups.items():
            if group.startswith("core"):
                console.print(f"[cyan]{group}[/cyan]: [dim]{', '.join(items)}[/dim]")
            else:
                console.print(f"[cyan]{group}[/cyan]")
                for item in items:
                    console.print(f"  {item}", highlight=False)
    elif cmd == "/detalhe":
        _detail[0] = not _detail[0]
        console.print(f"[green]Detalhe {'ligado' if _detail[0] else 'desligado'}.[/green]")
    elif cmd == "/travar":
        session.changes_unlocked = False
        session.all_unlocked = False
        session.controller.lock()
        console.print("[green]Tudo volta a pedir confirmação.[/green]")
    elif cmd == "/tela":
        if _confirm({"kind": "gui_unlock", "tool": "/tela", "args": {}, "risk": "gui"}):
            session.controller.unlock()
            console.print("[magenta]Controle de tela liberado até fechar a janela.[/magenta]")
    elif cmd == "/nos":
        with database.SessionLocal() as db:
            nodes.sync_from_inventory(db)
            rows = nodes.list_nodes(db)
        t = Table("id", "nome", "SO", "endereço", "daemon", "ssh")
        for n in rows:
            t.add_row(n["id"], n["name"][:28], n["os"], n["address"] or "-",
                      "[green]online[/green]" if n["online"] else n["status"], "sim" if n["ssh"] else "-")
        console.print(t)
    elif cmd == "/rota":
        with database.SessionLocal() as db:
            console.print_json(json.dumps(node_router.explain(db, arg), ensure_ascii=False, default=str))
    elif cmd == "/inscrever":
        with database.SessionLocal() as db:
            nodes.sync_from_inventory(db)
            try:
                code = nodes.create_enrollment(db, arg)
            except nodes.NodeError as exc:
                console.print(f"[red]{exc}[/red]")
                return True
        console.print(Panel(f"No aparelho, como usuário normal (não root), rode (válido por 30 min, uso único):\n"
                            f"  python3 agent/daemon.py enroll --hub {node_router.hub_url()} --node {arg} --code {code}\n"
                            f"  python3 agent/daemon.py install   # ou copie agent/daemon.py para ~/.az-node/az-node.py\n"
                            f"O hub precisa de HTTPS (exceto loopback em testes locais).", title=f"inscrever {arg}"))
    elif cmd == "/memoria" and arg.lower().startswith("revis"):
        with database.SessionLocal() as db:
            rev = knowledge.review(db)
        console.print(f"{rev['total']} itens na memória; [yellow]{rev['never_used']} nunca foram usados[/yellow]. "
                      "Origem: " + ", ".join(f"{k} ({v})" for k, v in rev["by_source"].items()))
        t = Table(title="Nunca usados (mais antigos primeiro)")
        for col in ("id", "origem", "idade", "texto"):
            t.add_column(col)
        for item in rev["candidates"]:
            t.add_row(str(item["id"]), item["source"], f"{item['age_days']} d", item["text"][:110])
        console.print(t)
        console.print("[dim]/esquecer <id> [id...] apaga itens; /esquecer arquivo <nome> apaga tudo de um arquivo.[/dim]")
    elif cmd == "/esquecer":
        with database.SessionLocal() as db:
            if arg.lower().startswith("arquivo "):
                out = knowledge.forget_source(db, arg[8:].strip())
                console.print(f"[green]{out['forgotten']} itens de '{out['file']}' apagados.[/green]")
            else:
                ids = [int(x) for x in arg.replace(",", " ").split() if x.isdigit()]
                done = [i for i in ids if knowledge.forget(db, i)["forgotten"]]
                console.print(f"[green]Apagados: {done or 'nenhum'}[/green]")
    elif cmd == "/memoria":
        with database.SessionLocal() as db:
            _show_cost(knowledge.cost_report(db))
    elif cmd == "/compactar":
        _offer_compaction(session)
    else:
        console.print("[dim]Comando desconhecido. /ajuda[/dim]")
    return True


def main() -> None:
    migrations.initialize_schema(database.engine)
    with database.SessionLocal() as db:
        try:
            nodes.sync_from_inventory(db)
        except Exception:  # noqa: BLE001 — inventário é opcional
            pass
    console.print(Panel("[bold]Agente Zero[/bold] — sessão contínua. /ajuda para comandos, /sair para encerrar.\n"
                        "Modelo: [green]local[/green] (qwen3.5). Leitura roda direto; mudanças pedem aprovação.",
                        border_style="cyan"))
    for conv_id in session_agent.pending_compactions():
        console.print(f"[yellow]A conversa #{conv_id} foi fechada sem compactar.[/yellow]")
        _offer_compaction(None, conv_id)
    session = session_agent.Session(confirm=_confirm, on_event=_event)
    session.start()
    if sentinel.list_watches() or sentinel.alive():
        _wake()      # havia esperas pendentes (ou outro vigia ligado): já acorda acompanhando
        console.print(f"[dim]Sentinela acordado: {len(sentinel.list_watches())} espera(s) pendente(s). /alertas[/dim]")
    while True:
        try:
            line = console.input("[bold cyan]você ›[/bold cyan] ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if not line:
            continue
        if line.startswith("/"):
            try:
                _slash(session, line)
            except EOFError:
                break
            continue
        try:
            with console.status("pensando…" if session.mode == "local" else "pensando (nuvem)…") as status:
                _spinner[0] = status
                try:
                    answer = session.ask(line)
                finally:
                    _spinner[0] = None
        except KeyboardInterrupt:
            console.print("[yellow]Turno interrompido.[/yellow]")
            continue
        except Exception as exc:  # noqa: BLE001
            console.print(f"[red]Erro: {type(exc).__name__}: {str(exc)[:200]}[/red]")
            continue
        console.print(Panel(answer, title="Agente Zero", border_style="cyan"))
    if _runner[0] is not None:
        _runner[0].shutdown()
    console.print("\n[dim]Encerrando…[/dim]")
    _offer_compaction(session)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit(0)
