#!/usr/bin/env python3
"""Varredura rápida de segurança (blindagem-seguranca).

Uso:  python3 varredura.py [pasta]   (padrão: pasta atual)

Procura sinais dos 8 ataques: segredos no código, XSS, SQL montado com texto, banco sem RLS, etc.
Só usa a biblioteca padrão. Acha SINAIS, não prova segurança: leia cada alerta antes de concluir.
Sai com código 1 se houver alerta grave.
"""
import os
import re
import subprocess
import sys

PULAR_PASTAS = {'.git', 'node_modules', 'dist', 'build', '.next', '.nuxt', '.output', '.vercel', '.svelte-kit',
                'venv', '.venv', 'env', '__pycache__', 'vendor', 'coverage', '.turbo', '.cache', 'target'}
EXT_CODIGO = {'.js', '.jsx', '.ts', '.tsx', '.mjs', '.cjs', '.vue', '.svelte', '.astro', '.html', '.htm',
              '.py', '.php', '.rb', '.go', '.java', '.kt', '.cs', '.sql', '.rules', '.json', '.yml', '.yaml',
              '.toml', '.env', '.sh', '.ini', '.cfg', '.conf', '.dart', '.swift', '.ps1', '.psm1', '.bat'}
MAX_BYTES = 1_000_000
MAX_LINHA = 1500  # linhas maiores são quase sempre código minificado

GRAVE, MEDIO, LEVE = '🔴 GRAVE', '🟡 MÉDIO', '🟢 LEVE'

SEGREDOS = [
    (r'sk-ant-[A-Za-z0-9_\-]{20,}', 'chave da Anthropic'),
    (r'sk-(proj-)?[A-Za-z0-9_\-]{20,}', 'chave estilo OpenAI'),
    (r'AKIA[0-9A-Z]{16}', 'chave da AWS'),
    (r'gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,}', 'token do GitHub'),
    (r'xox[abprs]-[A-Za-z0-9\-]{10,}', 'token do Slack'),
    (r'AIza[0-9A-Za-z_\-]{35}', 'chave do Google (confira se é só a pública do Firebase)'),
    (r'(sk|rk)_live_[A-Za-z0-9]{20,}', 'chave secreta do Stripe'),
    (r'-----BEGIN (RSA |EC |OPENSSH |)PRIVATE KEY-----', 'chave privada'),
    (r'eyJ[A-Za-z0-9_\-]{10,}\.eyJ[A-Za-z0-9_\-]*cm9sZSI6InNlcnZpY2Vfcm9sZS[A-Za-z0-9_\-]*\.[A-Za-z0-9_\-]+',
     'service_role do Supabase (acesso total ao banco)'),
    (r'(?i)(secret|senha|password|passwd|api[_-]?key|access[_-]?key|token|private[_-]?key)["\']?\s*[:=]\s*["\']'
     r'(?!process\.env|import\.meta|os\.environ|\$\{|<|your|seu|sua|xxx|example|exemplo|changeme|\*+)[^"\'\s]{12,}["\']',
     'possível segredo escrito no código'),
]

REGRAS = [
    # (regex, severidade, mensagem, extensões ou None = todas de código)
    (r'\.(innerHTML|outerHTML)\s*\+?=(?!\s*["\'`]\s*;?\s*$)', MEDIO, 'XSS: innerHTML/outerHTML com conteúdo — use textContent', None),
    (r'document\.write\s*\(|insertAdjacentHTML\s*\(', MEDIO, 'XSS: document.write/insertAdjacentHTML', None),
    (r'dangerouslySetInnerHTML', MEDIO, 'XSS: dangerouslySetInnerHTML — só com DOMPurify', None),
    (r'\bv-html\s*=|\{@html\s', MEDIO, 'XSS: v-html / {@html} — só com conteúdo sanitizado', None),
    (r'\|\s*safe\b|Markup\(|mark_safe\(', MEDIO, 'XSS: marcando texto como HTML seguro', None),
    (r'(?<![\w.])eval\s*\(|new\s+Function\s*\(', MEDIO, 'eval/new Function: executa texto como código', None),
    (r'(execute|executemany|query|raw|exec)\s*\(\s*f["\']', GRAVE, 'SQL injection: f-string dentro de consulta', ['.py']),
    (r'(execute|query|raw)\s*\(\s*["\'][^"\']*\b(SELECT|INSERT|UPDATE|DELETE)\b[^"\']*["\']\s*(\+|%\s|\.format\()', MEDIO,
     'SQL injection: consulta montada com + / % / .format', None),
    (r'(query|execute|raw|sql)\s*\(\s*`[^`]*\b(SELECT|INSERT|UPDATE|DELETE|WHERE)\b[^`]*\$\{', GRAVE,
     'SQL injection: template string com ${} na consulta', None),
    (r'\$queryRawUnsafe|\$executeRawUnsafe|sequelize\.literal\(', MEDIO, 'consulta crua insegura (ORM)', None),
    (r'shell\s*=\s*True', MEDIO, 'subprocess com shell=True: cuidado com texto do usuário', ['.py']),
    (r'child_process|\bexecSync\s*\(|\bexec\s*\(\s*`', LEVE, 'comando de sistema: confira se recebe texto do usuário', ['.js', '.ts', '.mjs', '.cjs']),
    (r'dangerouslyAllowBrowser\s*:\s*true', GRAVE, 'chave de IA usada direto no navegador', None),
    (r'(NEXT_PUBLIC|VITE|REACT_APP|EXPO_PUBLIC|PUBLIC)_[A-Z0-9_]*(SECRET|SERVICE_ROLE|PRIVATE|OPENAI|ANTHROPIC|STRIPE_SECRET)',
     GRAVE, 'segredo com prefixo público: vai parar no navegador', None),
    (r'(?i)service_role', MEDIO, 'service_role do Supabase citado: garanta que é só no servidor', ['.js', '.jsx', '.ts', '.tsx', '.vue', '.svelte', '.html']),
    (r'allow\s+(read|write|read,\s*write)\s*:\s*if\s+true', GRAVE, 'Firebase: regra aberta para todos', None),
    (r'(?i)using\s*\(\s*true\s*\)', MEDIO, 'Supabase: política using (true) — todos leem', ['.sql']),
    (r'(?i)security\s+definer', LEVE, 'função security definer fura a RLS: confira', ['.sql']),
    (r'Access-Control-Allow-Origin["\']?\s*[:,]\s*["\']\*|origin\s*:\s*["\']\*["\']|origin\s*:\s*true', LEVE,
     'CORS aberto para qualquer site', None),
    (r'verify\s*=\s*False|rejectUnauthorized\s*:\s*false|NODE_TLS_REJECT_UNAUTHORIZED', MEDIO, 'verificação de HTTPS desligada', None),
    (r'(?i)(md5|sha1)\s*\(.*(senha|password)', GRAVE, 'senha com hash fraco — use bcrypt/argon2', None),
    (r'debug\s*=\s*True|app\.run\([^)]*debug\s*=\s*True', LEVE, 'modo debug ligado (não use em produção)', ['.py']),
]
LITERAL_FIXO = re.compile(r'(innerHTML|outerHTML)\s*\+?=\s*(["\'])(?:(?!\2).)*\2\s*(;.*)?$')
REGRAS_C = [(re.compile(r), s, m, e) for r, s, m, e in REGRAS]
SEGREDOS_C = [(re.compile(r), m) for r, m in SEGREDOS]

achados = []


def add(sev, arq, linha, msg, trecho=''):
    achados.append((sev, arq, linha, msg, trecho.strip()[:140]))


def arquivos(raiz):
    for pasta, subpastas, nomes in os.walk(raiz):
        subpastas[:] = [d for d in subpastas if d not in PULAR_PASTAS and d != 'blindagem-seguranca']
        for n in nomes:
            caminho = os.path.join(pasta, n)
            ext = os.path.splitext(n)[1].lower()
            if n.startswith('.env'):
                ext = '.env'
            if ext not in EXT_CODIGO or '.min.' in n or n in ('package-lock.json', 'yarn.lock', 'pnpm-lock.yaml'):
                continue
            try:
                if os.path.getsize(caminho) > MAX_BYTES:
                    continue
            except OSError:
                continue
            yield caminho, ext


def no_git(raiz):
    try:
        r = subprocess.run(['git', '-C', raiz, 'ls-files'], capture_output=True, text=True, timeout=30)
        return set(r.stdout.splitlines()) if r.returncode == 0 else None
    except Exception:
        return None


def tem_chave_privada(caminho):
    try:
        with open(caminho, encoding='utf-8', errors='ignore') as f:
            return 'PRIVATE KEY-----' in f.read()
    except OSError:
        return False


def ler_gitignore(raiz):
    try:
        with open(os.path.join(raiz, '.gitignore'), encoding='utf-8', errors='ignore') as f:
            return f.read()
    except OSError:
        return None


def checar_supabase(raiz):
    """Tabelas criadas em migrações sem 'enable row level security'."""
    criadas, com_rls = {}, set()
    for caminho, ext in arquivos(raiz):
        if ext != '.sql':
            continue
        with open(caminho, encoding='utf-8', errors='ignore') as f:
            texto = f.read()
        for m in re.finditer(r'(?i)create\s+table\s+(if\s+not\s+exists\s+)?([\w."]+)', texto):
            nome = m.group(2).replace('"', '').split('.')[-1].lower()
            criadas.setdefault(nome, (caminho, texto[:m.start()].count('\n') + 1))
        for m in re.finditer(r'(?i)alter\s+table\s+(only\s+)?([\w."]+)\s+enable\s+row\s+level\s+security', texto):
            com_rls.add(m.group(2).replace('"', '').split('.')[-1].lower())
    usa_supabase = any(os.path.isdir(os.path.join(raiz, p)) for p in ('supabase',)) or criadas
    for nome, (arq, linha) in criadas.items():
        if nome not in com_rls and usa_supabase:
            add(GRAVE, os.path.relpath(arq, raiz), linha, f'tabela "{nome}" sem RLS ligada (qualquer um com a anon key pode ler)')


def main():
    raiz = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else '.')
    rastreados = no_git(raiz)

    # .env e arquivos de credencial no Git
    gi = ler_gitignore(raiz)
    if rastreados is not None:
        for f in rastreados:
            base = os.path.basename(f)
            if (base.startswith('.env') and base not in ('.env.example', '.env.sample', '.env.template')) \
                    or (base.endswith('.pem') and tem_chave_privada(os.path.join(raiz, f))) or re.match(r'(credentials|service-account).*\.json$', base):
                add(GRAVE, f, 0, 'arquivo de segredo está no Git (revogue as chaves e tire do repositório)')
    tem_env = any(n.startswith('.env') and n not in ('.env.example',) for n in os.listdir(raiz))
    if tem_env and (gi is None or not re.search(r'(?m)^\s*\.env', gi)):
        add(GRAVE, '.gitignore', 0, 'existe .env mas ele não está no .gitignore')

    for caminho, ext in arquivos(raiz):
        rel = os.path.relpath(caminho, raiz)
        try:
            with open(caminho, encoding='utf-8', errors='ignore') as f:
                linhas = f.readlines()
        except OSError:
            continue
        eh_env = ext == '.env'
        for i, linha in enumerate(linhas, 1):
            if len(linha) > MAX_LINHA:
                continue
            for rx, msg in SEGREDOS_C:
                if rx.search(linha):
                    if eh_env and rastreados is not None and rel not in rastreados:
                        break  # .env local fora do Git: é onde o segredo deve ficar
                    add(GRAVE, rel, i, f'segredo: {msg}', linha)
                    break
            for rx, sev, msg, exts in REGRAS_C:
                if exts and ext not in exts:
                    continue
                if rx.search(linha):
                    if msg.startswith('XSS: innerHTML') and LITERAL_FIXO.search(linha.rstrip()):
                        continue  # texto fixo, sem dado de fora
                    add(sev, rel, i, msg, linha)

    checar_supabase(raiz)

    # Pacotes: lembrete de auditoria
    if os.path.exists(os.path.join(raiz, 'package.json')):
        if not any(os.path.exists(os.path.join(raiz, l)) for l in ('package-lock.json', 'yarn.lock', 'pnpm-lock.yaml', 'bun.lockb', 'bun.lock')):
            add(LEVE, 'package.json', 0, 'sem lockfile: versões das dependências não estão fixadas')
    for req in ('requirements.txt',):
        p = os.path.join(raiz, req)
        if os.path.exists(p):
            with open(p, encoding='utf-8', errors='ignore') as f:
                soltos = [l.strip() for l in f if l.strip() and not l.startswith('#') and '==' not in l and not l.startswith('-')]
            if soltos:
                add(LEVE, req, 0, f'{len(soltos)} dependência(s) sem versão fixa (ex.: {soltos[0]})')

    ordem = {GRAVE: 0, MEDIO: 1, LEVE: 2}
    achados.sort(key=lambda a: (ordem[a[0]], a[1], a[2]))
    print(f'== Varredura de segurança: {raiz}')
    if not achados:
        print('Nenhum sinal encontrado. (Isso não prova segurança: confira checagem de dono, RLS e limites lendo o código.)')
    for sev, arq, linha, msg, trecho in achados:
        local = f'{arq}:{linha}' if linha else arq
        print(f'{sev}  {local}  {msg}')
        if trecho:
            print(f'      {trecho}')
    n = {s: sum(1 for a in achados if a[0] == s) for s in ordem}
    print(f'\nResumo: {n[GRAVE]} grave(s), {n[MEDIO]} médio(s), {n[LEVE]} leve(s).')
    print('Lembrete: a varredura não vê checagem de dono (ataque 2), limite de tentativas (6), prompt injection (7)')
    print('nem pacotes inventados (8). Esses exigem leitura do código — veja SKILL.md.')
    sys.exit(1 if n[GRAVE] else 0)


if __name__ == '__main__':
    main()
