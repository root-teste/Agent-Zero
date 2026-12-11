# AGENTS.md — Regras para Agentes de IA

## ⚠️ LEIA PRIMEIRO

**Este documento é obrigatório para qualquer agente de IA que trabalhe neste projeto.**

Se és um agente de IA (GPT, Claude, Gemini, Copilot, etc.), **DEVES seguir estas regras**. Não são sugestões — são requisitos de segurança e qualidade.

---

## 🎯 Princípios Fundamentais

### 1. SEGURANÇA > FUNCIONALIDADE
- **Nunca** sacrifiques segurança por conveniência
- **Nunca** desatives autenticação, validação ou contenção
- **Nunca** exposes informação interna em respostas de erro
- Se uma funcionalidade compromete segurança, **NÃO IMPLEMENTES** sem discussão

### 2. VALIDAÇÃO EM TODOS OS LIMITES
- Toda entrada externa é potencialmente maliciosa
- Valida, sanitiza e limita **sempre**
- Assume que dados de terceiros são não confiáveis
- **Nunca** executes código sem validação explícita

### 3. PRIVACIDADE POR DESIGN
- Dados privados **NUNCA** saem do núcleo sem autorização
- Logs **NUNCA** contêm segredos, tokens ou caminhos internos
- Respostas de erro **NUNCA** expõem stack traces ou detalhes técnicos
- Se não tens certeza, **pergunta** antes de implementar

### 4. MENOR PRIVILÉGIO
- Cada componente opera com mínimo de permissões
- Scripts não herdam identidade do processo principal
- Ferramentas têm escopo limitado e validado
- Dados sensíveis ficam em cofre/variáveis de ambiente, **nunca** em código

---

## 🚨 O QUE NUNCA FAZER (Lista Negra)

### ❌ Nunca Expor Informação Interna
```python
# ERRADO: Expõe caminho interno
raise HTTPException(500, f"Error at {__file__}:{lineno}")

# ERRADO: Expõe stack trace
except Exception as e:
    return {"error": str(e)}  # Pode conter paths, módulos, etc.

# ERRADO: Expõe IP interno
return {"server": "10.20.0.100"}

# CORRETO: Mensagem genérica
raise HTTPException(500, "Internal server error")
```

### ❌ Nunca Confiar em Entrada Externa
```python
# ERRADO: Execução direta de input do utilizador
exec(user_input)
eval(user_code)
os.system(user_command)

# ERRADO: SQL injection
query = f"SELECT * FROM users WHERE id = {user_id}"

# ERRADO: Shell injection
subprocess.run(f"ls {user_path}", shell=True)

# CORRETO: Validação + sanitização + parâmetros
cursor.execute("SELECT * FROM users WHERE id = ?", (user_id,))
subprocess.run(["ls", validated_path], shell=False)
```

### ❌ Nunca Desativar Proteções
```python
# ERRADO: Desativar auth "para testar"
@app.get("/admin")
def admin():  # Sem Depends(get_api_key)
    return {"secret": "data"}

# ERRADO: CORS wildcard em produção
app.add_middleware(CORSMiddleware, allow_origins=["*"])

# ERRADO: Rate limit desativado
if debug_mode:
    skip_rate_limit()  # NUNCA em produção

# CORRETO: Proteções sempre ativas
@app.get("/admin", dependencies=[Depends(get_api_key)])
def admin():
    return {"data": "protected"}
```

### ❌ Nunca Armazenar Dados Inseguros
```python
# ERRADO: Chave em plaintext
API_KEY = "sk-1234567890abcdef"

# ERRADO: Token em localStorage
localStorage.setItem("token", jwt)

# ERRADO: Credenciais em log
logger.info(f"Login: user={user}, pass={password}")

# CORRETO: Variáveis de ambiente
API_KEY = os.getenv("API_KEY")

# CORRETO: Cookie httpOnly
response.set_cookie("token", jwt, httponly=True, secure=True)

# CORRETO: Log sem segredos
logger.info(f"Login attempt: user={user}")
```

---

## ✅ O QUE SEMPRE FAZER (Lista Branca)

### ✅ Validação de Entrada
```python
# Pydantic para validação de schema
from pydantic import BaseModel, Field

class UserInput(BaseModel):
    name: str = Field(min_length=1, max_length=100, pattern=r"^[\w\s-]+$")
    email: str = Field(pattern=r"^[\w.-]+@[\w.-]+\.\w+$")
    age: int = Field(ge=0, le=150)

# Validação explícita
def validate_path(path: str) -> Path:
    resolved = Path(path).resolve()
    if not resolved.is_relative_to(ALLOWED_BASE):
        raise ValueError("Path traversal detected")
    return resolved
```

### ✅ Respostas de Erro Genéricas
```python
# Router com mensagens seguras
@router.post("/search")
def search(query: SearchRequest):
    try:
        results = memory.search(query.text)
    except MemoryUnavailable:
        # Mensagem genérica, sem detalhes internos
        raise HTTPException(503, "Search service unavailable")
    except Exception:
        # Log interno com detalhes, resposta genérica
        logger.exception("Search failed")
        raise HTTPException(500, "Internal error")
```

### ✅ Autenticação e Autorização
```python
# Dependência de auth obrigatória
from .security import get_api_key

@router.get("/protected", dependencies=[Depends(get_api_key)])
def protected_endpoint():
    return {"data": "secret"}

# Rate limiting
from .rate_limiter import require_rate_limit

@router.post("/generate", dependencies=[Depends(require_rate_limit)])
def generate():
    return {"result": "data"}
```

### ✅ Headers de Segurança
```python
@app.middleware("http")
async def security_headers(request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-XSS-Protection"] = "1; mode=block"
    return response
```

### ✅ Logs Sem Informação Sensível
```python
# Log de auditoria seguro
audit_logger.info({
    "event": "user.login",
    "user_id": user.id,
    "ip": request.client.host,
    "timestamp": datetime.utcnow().isoformat()
    # NUNCA: password, token, api_key, etc.
})

# Log de erro sem stack trace na resposta
try:
    risky_operation()
except Exception as e:
    # Log interno com detalhes
    logger.error(f"Operation failed: {e}", exc_info=True)
    # Resposta genérica
    raise HTTPException(500, "Operation failed")
```

---

## 🔒 Checklist de Segurança (Obrigatório)

Antes de submeter qualquer alteração, verifica:

### Autenticação e Autorização
- [ ] Nova rota tem autenticação? (`dependencies=[Depends(get_api_key)]`)
- [ ] Operações sensíveis requerem autorização adicional?
- [ ] Tokens têm expiração e são validados?

### Validação de Entrada
- [ ] Todos os campos têm validação (tipo, tamanho, formato)?
- [ ] Paths são validados contra traversal attacks?
- [ ] SQL usa queries parametrizadas?
- [ ] Shell commands usam `shell=False` e lista de argumentos?

### Respostas de Erro
- [ ] Erros **NÃO** expõem stack traces?
- [ ] Erros **NÃO** expõem caminhos internos?
- [ ] Erros **NÃO** expõem nomes de módulos?
- [ ] Mensagens são genéricas e seguras?

### Privacidade
- [ ] Dados privados ficam no núcleo local?
- [ ] Logs **NÃO** contêm segredos/tokens?
- [ ] Cookies são `httpOnly`, `secure`, `sameSite=strict`?
- [ ] Respostas têm `Cache-Control: no-store`?

### Segurança Web
- [ ] HTTPS obrigatório em produção?
- [ ] CORS com origens explícitas (não `*`)?
- [ ] CSRF protection em operações state-changing?
- [ ] Rate limiting ativo?
- [ ] Headers de segurança presentes?

### Isolamento
- [ ] Executor em sandbox (sem acesso ao host)?
- [ ] Scripts não herdam permissões do processo?
- [ ] Ferramentas têm escopo limitado?
- [ ] Timeout curto para operações externas?

### Testes
- [ ] Testes de segurança adicionados?
- [ ] Teste de penetração manual realizado?
- [ ] Validação de entrada testada com inputs maliciosos?
- [ ] Fuga de informação testada (verificar erros)?

---

## 📚 Documentação Obrigatória

### Para Novas Funcionalidades
```markdown
## Segurança

### Autenticação
- Endpoint requer auth? Sim/Não
- Tipo: API key / JWT / Session

### Validação
- Campos validados: [lista]
- Sanitização: [descrição]

### Respostas de Erro
- Mensagens genéricas? Sim/Não
- Exponho detalhes internos? Não

### Privacidade
- Dados privados envolvidos? [lista]
- Logs contêm segredos? Não

### Isolamento
- Executor em sandbox? Sim/Não
- Permissões mínimas? Sim/Não
```

### Para Alterações em Código Existente
```markdown
## Mudanças de Segurança

### O que mudou
- [descrição da alteração]

### Impacto na segurança
- [análise de riscos]

### Mitigações
- [contramedidas implementadas]

### Testes de segurança
- [testes adicionados]
```

---

## 🚨 Reportar Vulnerabilidades

Se encontrares uma vulnerabilidade:

1. **NÃO** a corrijas sozinho se for crítica
2. **NÃO** a publiques em commits públicos
3. **IMEDIATAMENTE** reporta ao maintainer
4. **DOCUMENTA** o impacto e possíveis exploits
5. **SUGERE** mitigações (mas não implementes sem aprovação)

**Contacto de segurança**: [inserir contacto seguro]

---

## 🎓 Recursos de Aprendizagem

### Leitura Obrigatória
- [OWASP Top 10](https://owasp.org/Top10/)
- [Python Security Best Practices](https://docs.python.org/3/library/security.html)
- [FastAPI Security](https://fastapi.tiangolo.com/tutorial/security/)
- [SQL Injection Prevention](https://owasp.org/www-community/attacks/SQL_Injection)

### Ferramentas de Análise
- **Bandit**: `bandit -r core/` (análise estática Python)
- **Safety**: `safety check` (vulnerabilidades em dependências)
- **pip-audit**: `pip-audit` (CVE em packages)
- **Semgrep**: `semgrep --config=auto .` (análise multifuncional)

---

## ⚖️ Consequências

**Violar estas regras resulta em:**
- Rejeição imediata do PR
- Revisão obrigatória de todo o código submetido
- Possível restrição de acesso ao repositório

**Segurança não é negociável. Se tens dúvidas, PERGUNTA.**

---

## 📝 Declaração do Agente

Ao trabalhar neste projeto, declaro que:

- [ ] Li e compreendi este documento
- [ ] Seguirei todas as regras aqui descritas
- [ ] Priorizarei segurança sobre funcionalidade
- [ ] Reportarei vulnerabilidades imediatamente
- [ ] Nunca desativarei proteções de segurança
- [ ] Validarei todas as entradas externas
- [ ] Nunca exporei informação interna em erros

**Assinatura do agente**: [nome do agente + data]

---

**Versão**: 1.0  
**Última atualização**: 2026-11-01  
**Status**: Obrigatório para todos os agentes
