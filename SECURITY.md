# Security Policy — Agente Zero

## ⚠️ REGRA FUNDAMENTAL

**Tudo deve ser funcional E seguro. Nunca sacrifique segurança por funcionalidade.**

Esta aplicação foi desenhada para acesso local, mas pode ser exposta publicamente com as devidas proteções. **Qualquer alteração deve considerar o cenário de acesso remoto por URL pública.**

## 🎯 Princípios de Segurança

### 1. Defesa em Profundidade
- Múltiplas camadas de proteção (auth, rate limit, validação, contenção)
- Nenhum componente único deve comprometer o sistema inteiro
- Assume-se que qualquer entrada pode ser maliciosa

### 2. Menor Privilégio
- Cada componente opera com o mínimo de permissões necessárias
- Scripts e ferramentas não herdam identidade do processo principal
- Dados privados nunca saem do núcleo sem autorização explícita

### 3. Validação em Todos os Limites
- Entrada do utilizador: validada, sanitizada, limitada
- Respostas da API: sem stack traces, sem caminhos internos, sem detalhes técnicos
- Dados de terceiros: tratados como não confiáveis, nunca executados

### 4. Segurança por Design
- Autenticação obrigatória em todas as rotas
- Rate limiting por cliente/IP
- Proteção CSRF em operações sensíveis
- Headers de segurança em todas as respostas
- Logs sem informação sensível

## 🔐 Regras para Acesso Público

### AUTENTICAÇÃO (Obrigatória)
```
✅ API: x-api-key obrigatório em todas as rotas
✅ UI: Login obrigatório antes de acesso
✅ Sessões: Timeout de inatividade, renovação segura
✅ Tokens: Assinados, com expiração, não armazenados em plaintext
```

### PROTEÇÃO DE REDE (Obrigatória)
```
✅ HTTPS/TLS: Obrigatório para acesso público (nunca HTTP)
✅ CORS: Origens permitidas explicitamente (não wildcard *)
✅ CSP: Content Security Policy restritiva
✅ Headers: X-Frame-Options, X-Content-Type-Options, etc.
```

### CONTENÇÃO (Obrigatória)
```
✅ Rate limiting: Por IP e por usuário autenticado
✅ Validação de entrada: Todos os campos validados/sanitizados
✅ Isolação: Executor em sandbox, sem acesso ao sistema host
✅ Fuga de informação: Zero stack traces, zero caminhos internos
```

### PRIVACIDADE (Obrigatória)
```
✅ Dados privados: Nunca saem do núcleo sem autorização explícita
✅ Logs: Sem segredos, sem tokens, sem conteúdo sensível
✅ Cache: no-store em todas as respostas sensíveis
✅ Cookies: Secure, HttpOnly, SameSite=Strict
```

## 🚨 O QUE NUNCA FAZER

### ❌ Nunca expor informação interna
- Stack traces em respostas HTTP
- Caminhos de ficheiros (C:\, /home/, etc.)
- Nomes de módulos Python (core., routers., etc.)
- Detalhes de exceções (str(exc))
- IPs internos, nomes de host, credenciais

### ❌ Nunca confiar em entrada externa
- Executar código sem validação
- Aceitar URLs/arquivos sem sanitização
- Confiar em headers de cliente sem verificação
- Permitir SQL/command injection

### ❌ Nunca desativar proteções "por conveniência"
- Autenticação em produção
- Rate limiting
- Validação de entrada
- Headers de segurança
- Isolamento do executor

### ❌ Nunca armazenar dados sensíveis de forma insegura
- Chaves API em plaintext
- Tokens em localStorage (usar httpOnly cookies)
- Credenciais em logs
- Segredos em repositório Git

## 🛡️ Checklist de Segurança para Novas Funcionalidades

Antes de mergear qualquer PR:

- [ ] **Autenticação**: A nova funcionalidade requer auth? Está protegida?
- [ ] **Validação**: Todas as entradas são validadas/sanitizadas?
- [ ] **Rate limiting**: Pode ser abusada? Precisa de limite próprio?
- [ ] **Fuga de informação**: Respostas de erro são genéricas?
- [ ] **Privacidade**: Dados privados podem sair do núcleo?
- [ ] **Isolamento**: Executor está em sandbox? Permissões mínimas?
- [ ] **Logs**: Algum segredo ou dado sensível nos logs?
- [ ] **Headers**: Headers de segurança presentes?
- [ ] **CORS**: Origens permitidas são explícitas?
- [ ] **Testes**: Testes de segurança adicionados?

## 🔒 Configuração para Acesso Público

### 1. HTTPS Obrigatório
```bash
# NUNCA expor HTTP em produção
# Use reverse proxy (nginx, Caddy) com TLS
# Ou Tailscale com HTTPS automático
```

### 2. Autenticação da UI
```bash
# Configurar em .env
UI_AUTH_ENABLED=true
UI_AUTH_SECRET=<random-64-chars>
UI_SESSION_TIMEOUT=3600  # 1 hora
```

### 3. Domínios Permitidos
```bash
# CORS restritivo
ALLOWED_ORIGINS=https://seu-dominio.com
# NUNCA use * em produção
```

### 4. Rate Limiting Ajustado
```bash
# Mais restritivo para acesso público
RATE_LIMIT_CHAT=5       # 5 msg/min por usuário
RATE_LIMIT_GENERAL=60   # 60 req/min por usuário
```

### 5. Contenção de Rede
```bash
# Executor isolado
EXECUTOR_SANDBOX=true
EXECUTOR_NETWORK=none   # Sem rede para scripts
EXECUTOR_TIMEOUT=30     # Timeout curto
```

## 📊 Monitorização de Segurança

### Logs de Auditoria
```
✅ login.success / login.failed
✅ conversation.created / deleted
✅ message.sent
✅ tool.executed
✅ delegation.prepared / approved / sent
✅ rate_limit.exceeded
✅ auth.failed
```

### Alertas de Segurança
```
⚠️ Múltiplas falhas de autenticação (brute force)
⚠️ Rate limit excedido repetidamente
⚠️ Tentativas de acesso a rotas protegidas sem auth
⚠️ Padrões de uso anormais (picos, automação)
⚠️ Erros de validação suspeitos (injection attempts)
```

## 🔍 Auditoria e Pentest

### Antes de Exposição Pública
1. **Revisão de código**: Todas as rotas têm auth?
2. **Testes de penetração**: Ferramentas como OWASP ZAP
3. **Análise de dependências**: `pip-audit`, `safety check`
4. **Revisão de configuração**: HTTPS, CORS, headers
5. **Teste de carga**: Rate limiting funciona sob carga?

### Regularmente (trimestral)
1. **Atualização de dependências**: Vulnerabilidades conhecidas
2. **Revisão de logs**: Padrões suspeitos
3. **Teste de autenticação**: Bypass attempts
4. **Revisão de permissões**: Princípio do menor privilégio
5. **Backup e recuperação**: Testar restauração

## 📚 Recursos e Referências

### OWASP Top 10 (2021)
- [A01: Broken Access Control](https://owasp.org/Top10/A01_2021-Broken_Access_Control/)
- [A02: Cryptographic Failures](https://owasp.org/Top10/A02_2021-Cryptographic_Failures/)
- [A03: Injection](https://owasp.org/Top10/A03_2021-Injection/)
- [A07: Identification and Authentication Failures](https://owasp.org/Top10/A07_2021-Identification_and_Authentication_Failures/)

### Ferramentas Recomendadas
- **OWASP ZAP**: Web app pentest
- **pip-audit**: Vulnerabilidades em dependências Python
- **Bandit**: Análise estática de segurança Python
- **Safety**: Check de vulnerabilidades em packages
- **Semgrep**: Análise estática multifuncional

## 🤝 Responsabilidade

**Todos os contribuidores são responsáveis pela segurança.**

- Se encontrares uma vulnerabilidade: reporta imediatamente
- Se não tiveres certeza sobre segurança: pergunta antes de mergear
- Se uma funcionalidade compromete segurança: não implementes sem discussão
- Se um teste de segurança falhar: corrige antes de continuar

**Segurança não é negociável. Funcionalidade sem segurança é um bug.**

---

**Última atualização**: 2026-11-01
**Versão**: 1.0
**Estado**: Ativo
