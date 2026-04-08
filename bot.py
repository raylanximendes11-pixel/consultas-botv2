#!/usr/bin/env python3
"""
Bot de Consultas Rápidas - Ultra Completo com Interface Híbrida
Comandos slash + botões inline.
Comandos: /ip, /cnpj, /cpf, /tel, /cep, /bin, /email, /nome, /meuip, /stats, /limpar, /ping,
          /placa, /ddd, /cotacao, /whatsapp, /clima, /feriados, /convert, /btc, /eth
"""

import asyncio
import aiohttp
import aiodns
import ipaddress
import logging
import re
from datetime import datetime, timedelta
from typing import Any, Dict, Optional, Tuple

from bs4 import BeautifulSoup
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.constants import ParseMode
from telegram.ext import (
    Application,
    CommandHandler,
    MessageHandler,
    CallbackQueryHandler,
    ContextTypes,
    filters,
)

# ========================= CONFIGURAÇÕES =========================
import os
TOKEN = os.getenv("TOKEN")

CACHE_TTL = {
    "cnpj": 600,
    "cep": 600,
    "ip": 300,
    "tel": 300,
    "bin": 3600,
    "email": 600,
    "nome": 600,
    "placa": 86400,
    "ddd": 86400,
    "cotacao": 60,
    "clima": 1800,
    "feriados": 3600,
    "conversao": 30,
}

TIMEOUT_TOTAL = 12

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger(__name__)

# ========================= CACHE =========================
class SuperCache:
    def __init__(self):
        self._data: Dict[str, Tuple[Any, datetime]] = {}

    def get(self, key: str) -> Optional[Any]:
        if key in self._data:
            value, expires = self._data[key]
            if datetime.now() < expires:
                return value
            del self._data[key]
        return None

    def set(self, key: str, value: Any, ttl: int = 300):
        expires = datetime.now() + timedelta(seconds=ttl)
        self._data[key] = (value, expires)

    def clear(self):
        self._data.clear()

    def size(self) -> int:
        return len(self._data)

cache = SuperCache()
user_states = {}

# ========================= SESSÃO HTTP =========================
_http_session: Optional[aiohttp.ClientSession] = None

async def get_http_session() -> aiohttp.ClientSession:
    global _http_session
    if _http_session is None or _http_session.closed:
        connector = aiohttp.TCPConnector(limit=100, limit_per_host=30, ttl_dns_cache=300)
        timeout = aiohttp.ClientTimeout(total=TIMEOUT_TOTAL)
        _http_session = aiohttp.ClientSession(connector=connector, timeout=timeout)
        logger.info("Nova sessão HTTP criada")
    return _http_session

async def close_http_session():
    global _http_session
    if _http_session and not _http_session.closed:
        await _http_session.close()
        logger.info("Sessão HTTP fechada")

# ========================= AUXILIARES =========================
def limpar_numeros(texto: str) -> str:
    return re.sub(r"[^0-9]", "", texto)

def escape_markdown_v2(text: str) -> str:
    if not isinstance(text, str):
        text = str(text)
    chars = r"_*[]()~`>#+-=|{}.!"
    return "".join(f"\\{c}" if c in chars else c for c in text)

def formatar_resposta(titulo: str, campos: Dict[str, str]) -> str:
    linhas = [f"*{escape_markdown_v2(titulo)}*"]
    for chave, valor in campos.items():
        if valor and valor != "N/A" and valor != "":
            linhas.append(f"• *{escape_markdown_v2(chave)}:* {escape_markdown_v2(valor)}")
    return "\n".join(linhas) if len(linhas) > 1 else "❌ Sem dados"

# ========================= MENU PRINCIPAL =========================
def menu_principal():
    keyboard = [
        [InlineKeyboardButton("🌐 IP / Geolocalização", callback_data="menu_ip")],
        [InlineKeyboardButton("🏢 CNPJ / CPF", callback_data="menu_cpf_cnpj")],
        [InlineKeyboardButton("📱 Telefone / WhatsApp", callback_data="menu_tel")],
        [InlineKeyboardButton("📮 CEP / Endereço", callback_data="menu_cep")],
        [InlineKeyboardButton("💳 Cartão (BIN)", callback_data="menu_bin")],
        [InlineKeyboardButton("✉️ E-mail / Nome", callback_data="menu_email_nome")],
        [InlineKeyboardButton("🚗 Placa / DDD", callback_data="menu_placa_ddd")],
        [InlineKeyboardButton("💱 Câmbio / Conversor", callback_data="menu_cambio")],
        [InlineKeyboardButton("⛅ Clima / Feriados", callback_data="menu_clima_feriados")],
        [InlineKeyboardButton("📊 Estatísticas", callback_data="menu_stats")],
        [InlineKeyboardButton("🔄 Limpar Cache", callback_data="menu_limpar")],
        [InlineKeyboardButton("🏓 Ping", callback_data="menu_ping")],
    ]
    return InlineKeyboardMarkup(keyboard)

# ========================= VALIDAÇÕES =========================
def cpf_valido(cpf: str) -> bool:
    cpf = limpar_numeros(cpf)
    if len(cpf) != 11 or cpf == cpf[0] * 11:
        return False
    soma = sum(int(cpf[i]) * (10 - i) for i in range(9))
    dig1 = (soma * 10 % 11) % 10
    soma += dig1 * 2
    dig2 = (soma * 10 % 11) % 10
    return cpf[9] == str(dig1) and cpf[10] == str(dig2)

def cnpj_valido(cnpj: str) -> bool:
    cnpj = limpar_numeros(cnpj)
    if len(cnpj) != 14:
        return False
    pesos1 = [5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2]
    soma = sum(int(cnpj[i]) * pesos1[i] for i in range(12))
    dig1 = 0 if (soma % 11) < 2 else 11 - (soma % 11)
    if int(cnpj[12]) != dig1:
        return False
    pesos2 = [6, 5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2]
    soma = sum(int(cnpj[i]) * pesos2[i] for i in range(13))
    dig2 = 0 if (soma % 11) < 2 else 11 - (soma % 11)
    return int(cnpj[13]) == dig2

def ip_valido(ip: str) -> bool:
    try:
        ipaddress.ip_address(ip)
        return True
    except ValueError:
        return False

def cep_valido(cep: str) -> bool:
    return len(limpar_numeros(cep)) == 8

def email_valido(email: str) -> bool:
    regex = r"^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$"
    return re.match(regex, email) is not None

def placa_valida(placa: str) -> bool:
    placa = placa.upper().strip()
    return bool(re.match(r"^[A-Z]{3}[0-9][0-9A-Z][0-9]{2}$", placa))

# ========================= CONSULTAS (TODAS IMPLEMENTADAS) =========================
async def meu_ip(session: aiohttp.ClientSession) -> str:
    for url in ["https://api.ipify.org", "https://icanhazip.com", "https://ifconfig.me/ip"]:
        try:
            async with session.get(url) as resp:
                ip = (await resp.text()).strip()
                if ip_valido(ip):
                    return ip
        except Exception:
            continue
    return "0.0.0.0"

async def geo_ip(ip: str, session: aiohttp.ClientSession) -> Dict[str, str]:
    if not ip_valido(ip):
        return {"erro": "IP inválido"}
    cache_key = f"geo_{ip}"
    cached = cache.get(cache_key)
    if cached:
        return cached
    apis = [
        lambda: session.get(f"http://ip-api.com/json/{ip}?fields=status,country,city,regionName,isp,lat,lon"),
        lambda: session.get(f"https://ipinfo.io/{ip}/json"),
        lambda: session.get(f"https://freegeoip.app/json/{ip}"),
        lambda: session.get(f"https://ipwho.is/{ip}"),
    ]
    resultado = {}
    for api_call in apis:
        try:
            async with (await api_call()) as resp:
                if resp.status == 200:
                    data = await resp.json()
                    if "status" in data and data["status"] == "fail":
                        continue
                    resultado = {
                        "pais": data.get("country") or data.get("country_name") or "N/A",
                        "cidade": data.get("city") or "N/A",
                        "regiao": data.get("region") or data.get("regionName") or "N/A",
                        "isp": data.get("isp") or data.get("org") or "N/A",
                        "lat": str(data.get("lat", "")),
                        "lon": str(data.get("lon", "")),
                    }
                    if resultado["pais"] != "N/A":
                        break
        except Exception:
            continue
    cache.set(cache_key, resultado, CACHE_TTL["ip"])
    return resultado or {"erro": "Não foi possível geolocalizar"}

async def cnpj_info(cnpj: str, session: aiohttp.ClientSession) -> Dict[str, str]:
    cnpj = limpar_numeros(cnpj)
    if len(cnpj) != 14 or not cnpj_valido(cnpj):
        return {"erro": "CNPJ inválido"}
    cache_key = f"cnpj_{cnpj}"
    cached = cache.get(cache_key)
    if cached:
        return cached
    resultado = {}
    try:
        async with session.get(f"https://brasilapi.com.br/api/cnpj/v1/{cnpj}") as resp:
            if resp.status == 200:
                data = await resp.json()
                resultado = {
                    "Razão Social": data.get("razao_social", "N/A"),
                    "Fantasia": data.get("nome_fantasia", "N/A"),
                    "Atividade Principal": data.get("cnae_fiscal_descricao", "N/A"),
                    "Porte": data.get("porte", "N/A"),
                    "Município": f"{data.get('municipio', 'N/A')} - {data.get('uf', 'N/A')}",
                    "Status": data.get("situacao_cadastral", "N/A"),
                }
    except Exception:
        pass
    if not resultado:
        try:
            async with session.get(f"https://receitaws.com.br/v1/cnpj/{cnpj}") as resp:
                if resp.status == 200:
                    data = await resp.json()
                    if "erro" not in data:
                        resultado = {
                            "Razão Social": data.get("nome", "N/A"),
                            "Fantasia": data.get("fantasia", "N/A"),
                            "Atividade Principal": (data.get("atividade_principal", [{}])[0].get("text", "N/A")),
                            "Porte": data.get("porte", "N/A"),
                            "Município": f"{data.get('municipio', 'N/A')} - {data.get('uf', 'N/A')}",
                            "Status": data.get("situacao", "N/A"),
                        }
        except Exception:
            pass
    cache.set(cache_key, resultado, CACHE_TTL["cnpj"])
    return resultado or {"erro": "CNPJ não encontrado"}

async def cep_info(cep: str, session: aiohttp.ClientSession) -> Dict[str, str]:
    cep = limpar_numeros(cep)
    if len(cep) != 8:
        return {"erro": "CEP deve ter 8 dígitos"}
    cache_key = f"cep_{cep}"
    cached = cache.get(cache_key)
    if cached:
        return cached
    resultado = {}
    try:
        async with session.get(f"https://viacep.com.br/ws/{cep}/json/") as resp:
            if resp.status == 200:
                data = await resp.json()
                if "erro" not in data:
                    resultado = {
                        "Logradouro": data.get("logradouro", "N/A"),
                        "Bairro": data.get("bairro", "N/A"),
                        "Cidade": data.get("localidade", "N/A"),
                        "UF": data.get("uf", "N/A"),
                        "CEP": data.get("cep", "N/A"),
                    }
    except Exception:
        pass
    cache.set(cache_key, resultado, CACHE_TTL["cep"])
    return resultado or {"erro": "CEP não encontrado"}

async def tel_info(numero: str, session: aiohttp.ClientSession) -> Dict[str, str]:
    numero = limpar_numeros(numero)
    if len(numero) < 10 or len(numero) > 11:
        return {"erro": "Telefone deve ter 10 ou 11 dígitos (com DDD)"}
    cache_key = f"tel_{numero}"
    cached = cache.get(cache_key)
    if cached:
        return cached
    resultado = {}
    try:
        url = f"https://br.tellows.com/numero/{numero}"
        async with session.get(url) as resp:
            if resp.status == 200:
                soup = BeautifulSoup(await resp.text(), "html.parser")
                score_div = soup.find("div", class_="score")
                if score_div:
                    resultado["Score Tellows"] = score_div.text.strip()
                comments = soup.find("div", class_="comments")
                if comments:
                    resultado["Comentários"] = comments.text.strip()[:200]
    except Exception:
        pass
    cache.set(cache_key, resultado, CACHE_TTL["tel"])
    return resultado or {"erro": "Não foi possível obter informações"}

async def bin_info(bin_num: str, session: aiohttp.ClientSession) -> Dict[str, str]:
    bin_num = limpar_numeros(bin_num)[:6]
    if len(bin_num) != 6:
        return {"erro": "BIN deve ter os primeiros 6 dígitos do cartão"}
    cache_key = f"bin_{bin_num}"
    cached = cache.get(cache_key)
    if cached:
        return cached
    resultado = {}
    try:
        async with session.get(f"https://lookup.binlist.net/{bin_num}") as resp:
            if resp.status == 200:
                data = await resp.json()
                resultado = {
                    "Bandeira": data.get("scheme", "N/A"),
                    "Tipo": data.get("type", "N/A"),
                    "Banco": data.get("bank", {}).get("name", "N/A"),
                    "País": data.get("country", {}).get("name", "N/A"),
                }
    except Exception:
        pass
    cache.set(cache_key, resultado, CACHE_TTL["bin"])
    return resultado or {"erro": "BIN não encontrado"}

async def email_verificar(email: str, session: aiohttp.ClientSession) -> Dict[str, str]:
    if not email_valido(email):
        return {"erro": "Formato de e-mail inválido"}
    cache_key = f"email_{email.lower()}"
    cached = cache.get(cache_key)
    if cached:
        return cached
    dominio = email.split("@")[1].lower()
    resultado = {"Formato": "✅ Válido"}
    try:
        resolver = aiodns.DNSResolver()
        mx_records = await resolver.query(dominio, "MX")
        if mx_records:
            mx_hosts = [str(r.host) for r in mx_records]
            resultado["Servidores MX"] = ", ".join(mx_hosts[:3])
            resultado["Status"] = "✅ Domínio aceita e-mail"
        else:
            resultado["Status"] = "⚠️ Domínio sem servidor MX (pode não receber e-mails)"
    except Exception as e:
        logger.warning(f"Falha MX para {dominio}: {e}")
        resultado["Status"] = "⚠️ Não foi possível verificar o domínio"
    cache.set(cache_key, resultado, CACHE_TTL["email"])
    return resultado

async def nome_info(nome: str, session: aiohttp.ClientSession) -> Dict[str, str]:
    if not nome or len(nome) < 2:
        return {"erro": "Nome muito curto"}
    cache_key = f"nome_{nome.lower().strip()}"
    cached = cache.get(cache_key)
    if cached:
        return cached
    resultado = {}
    try:
        async with session.get(f"https://api.agify.io/?name={nome}") as resp:
            if resp.status == 200:
                data = await resp.json()
                if data.get("age"):
                    resultado["Idade estimada"] = str(data["age"])
    except Exception:
        pass
    try:
        async with session.get(f"https://api.genderize.io/?name={nome}") as resp:
            if resp.status == 200:
                data = await resp.json()
                if data.get("gender"):
                    genero = data["gender"]
                    prob = data.get("probability", 0)
                    resultado["Gênero"] = f"{genero} ({prob*100:.1f}%)"
    except Exception:
        pass
    try:
        async with session.get(f"https://api.nationalize.io/?name={nome}") as resp:
            if resp.status == 200:
                data = await resp.json()
                if data.get("country"):
                    pais = data["country"][0]["country_id"]
                    prob = data["country"][0]["probability"]
                    resultado["Nacionalidade provável"] = f"{pais} ({prob*100:.1f}%)"
    except Exception:
        pass
    if not resultado:
        resultado["erro"] = "Nenhuma informação encontrada"
    cache.set(cache_key, resultado, CACHE_TTL["nome"])
    return resultado

async def placa_info(placa: str, session: aiohttp.ClientSession) -> Dict[str, str]:
    placa = placa.upper().strip()
    if not placa_valida(placa):
        return {"erro": "Placa inválida (ex: ABC1234)"}
    cache_key = f"placa_{placa}"
    cached = cache.get(cache_key)
    if cached:
        return cached
    resultado = {}
    try:
        async with session.get(f"https://brasilapi.com.br/api/placa/v1/{placa}") as resp:
            if resp.status == 200:
                data = await resp.json()
                resultado = {
                    "Modelo": data.get("modelo", "N/A"),
                    "Marca": data.get("marca", "N/A"),
                    "Ano": data.get("ano", "N/A"),
                    "Cor": data.get("cor", "N/A"),
                    "Município": data.get("municipio", "N/A"),
                    "UF": data.get("uf", "N/A"),
                }
    except Exception:
        pass
    cache.set(cache_key, resultado, CACHE_TTL["placa"])
    return resultado or {"erro": "Placa não encontrada"}

async def ddd_info(ddd: str, session: aiohttp.ClientSession) -> Dict[str, str]:
    ddd = limpar_numeros(ddd)
    if len(ddd) != 2:
        return {"erro": "DDD deve ter 2 dígitos"}
    cache_key = f"ddd_{ddd}"
    cached = cache.get(cache_key)
    if cached:
        return cached
    resultado = {}
    try:
        async with session.get(f"https://brasilapi.com.br/api/ddd/v1/{ddd}") as resp:
            if resp.status == 200:
                data = await resp.json()
                cidades = [f"{c['cidade']} ({c['uf']})" for c in data.get("cities", [])]
                resultado = {
                    "Cidades": ", ".join(cidades[:10]) + ("..." if len(cidades) > 10 else ""),
                    "Total": str(len(cidades)),
                }
            else:
                resultado = {"erro": "DDD não encontrado"}
    except Exception:
        resultado = {"erro": "Erro ao consultar DDD"}
    cache.set(cache_key, resultado, CACHE_TTL["ddd"])
    return resultado

async def cotacao_moedas(session: aiohttp.ClientSession) -> Dict[str, str]:
    cache_key = "cotacao_all"
    cached = cache.get(cache_key)
    if cached:
        return cached
    resultado = {}
    try:
        async with session.get("https://economia.awesomeapi.com.br/json/last/USD-BRL,EUR-BRL,BTC-BRL") as resp:
            if resp.status == 200:
                data = await resp.json()
                resultado = {
                    "USD/BRL": f"R$ {float(data['USDBRL']['bid']):.2f}",
                    "EUR/BRL": f"R$ {float(data['EURBRL']['bid']):.2f}",
                    "BTC/BRL": f"R$ {float(data['BTCBRL']['bid']):.2f}",
                    "Atualização": data['USDBRL']['create_date'][:19],
                }
            else:
                resultado = {"erro": "Falha na cotação"}
    except Exception:
        resultado = {"erro": "Erro ao obter cotações"}
    cache.set(cache_key, resultado, CACHE_TTL["cotacao"])
    return resultado

async def whatsapp_valido(numero: str) -> Dict[str, str]:
    numero = limpar_numeros(numero)
    if len(numero) not in (10, 11):
        return {"erro": "Número deve ter 10 ou 11 dígitos"}
    ddd = numero[:2]
    parte = numero[2:]
    if len(parte) == 9 and parte[0] == '9':
        return {"status": "✅ Formato válido para WhatsApp", "DDD": ddd}
    elif len(parte) == 8:
        return {"status": "⚠️ Número fixo ou celular antigo (pode não ser WhatsApp)", "DDD": ddd}
    else:
        return {"erro": "Número inválido para WhatsApp Brasil"}

async def clima_cidade(cidade: str, session: aiohttp.ClientSession) -> Dict[str, str]:
    cache_key = f"clima_{cidade.lower().strip()}"
    cached = cache.get(cache_key)
    if cached:
        return cached
    resultado = {}
    try:
        url = f"https://wttr.in/{cidade}?format=j1"
        async with session.get(url) as resp:
            if resp.status == 200:
                data = await resp.json()
                current = data.get("current_condition", [{}])[0]
                resultado = {
                    "Temperatura": current.get("temp_C", "N/A") + "°C",
                    "Sensação térmica": current.get("FeelsLikeC", "N/A") + "°C",
                    "Umidade": current.get("humidity", "N/A") + "%",
                    "Vento": current.get("windspeedKmph", "N/A") + " km/h",
                    "Condição": current.get("weatherDesc", [{}])[0].get("value", "N/A"),
                }
            else:
                resultado = {"erro": "Cidade não encontrada"}
    except Exception:
        resultado = {"erro": "Erro ao consultar clima"}
    cache.set(cache_key, resultado, CACHE_TTL["clima"])
    return resultado

async def feriados_nacionais(ano: int, session: aiohttp.ClientSession) -> Dict[str, str]:
    cache_key = f"feriados_{ano}"
    cached = cache.get(cache_key)
    if cached:
        return cached
    resultado = {}
    try:
        async with session.get(f"https://brasilapi.com.br/api/feriados/v1/{ano}") as resp:
            if resp.status == 200:
                data = await resp.json()
                feriados_lista = [f"{f['date']} - {f['name']}" for f in data]
                resultado = {
                    "Feriados": "\n".join(feriados_lista[:15]) + ("..." if len(feriados_lista) > 15 else ""),
                    "Total": str(len(feriados_lista)),
                }
            else:
                resultado = {"erro": "Feriados não encontrados"}
    except Exception:
        resultado = {"erro": "Erro ao consultar feriados"}
    cache.set(cache_key, resultado, CACHE_TTL["feriados"])
    return resultado

async def converter_moeda(valor: float, de_moeda: str, para_moeda: str, session: aiohttp.ClientSession) -> Optional[float]:
    de_moeda = de_moeda.upper()
    para_moeda = para_moeda.upper()
    cache_key = f"conversao_{de_moeda}_{para_moeda}"
    taxa = cache.get(cache_key)
    if taxa is None:
        try:
            url = f"https://economia.awesomeapi.com.br/json/last/{de_moeda}-{para_moeda}"
            async with session.get(url) as resp:
                if resp.status == 200:
                    data = await resp.json()
                    key = f"{de_moeda}{para_moeda}"
                    if key in data:
                        taxa = float(data[key]["bid"])
                        cache.set(cache_key, taxa, CACHE_TTL["conversao"])
                    else:
                        url_inv = f"https://economia.awesomeapi.com.br/json/last/{para_moeda}-{de_moeda}"
                        async with session.get(url_inv) as resp2:
                            if resp2.status == 200:
                                data2 = await resp2.json()
                                key2 = f"{para_moeda}{de_moeda}"
                                if key2 in data2:
                                    taxa = 1.0 / float(data2[key2]["bid"])
                                    cache.set(cache_key, taxa, CACHE_TTL["conversao"])
                else:
                    return None
        except Exception:
            return None
    if taxa is None:
        return None
    return valor * taxa

# ========================= HANDLERS DE COMANDOS SLASH =========================
async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    texto = (
        "*🔍 Bot de Consultas Rápidas - Ultra Completo*\n\n"
        "Use os comandos abaixo **ou** os botões do menu.\n\n"
        "• `/meuip` – seu IP público\n"
        "• `/ip 8.8.8.8` – geolocalização\n"
        "• `/cnpj 12345678000199` – consulta CNPJ\n"
        "• `/cpf 12345678909` – valida CPF\n"
        "• `/tel 11999999999` – reputação (Tellows)\n"
        "• `/cep 01001000` – endereço\n"
        "• `/bin 491748` – informações do cartão\n"
        "• `/email usuario@dominio.com` – verifica MX\n"
        "• `/nome João` – idade/gênero/nacionalidade\n"
        "• `/placa ABC1234` – dados do veículo\n"
        "• `/ddd 11` – cidades por DDD\n"
        "• `/cotacao` – câmbio USD/EUR/BTC\n"
        "• `/whatsapp 11999999999` – valida formato\n"
        "• `/clima São Paulo` – previsão do tempo\n"
        "• `/feriados 2025` – feriados nacionais\n"
        "• `/convert 100 USD` – conversor de moedas\n"
        "• `/btc` – cotação Bitcoin\n"
        "• `/eth` – cotação Ethereum\n"
        "• `/stats` – estatísticas\n"
        "• `/limpar` – limpa cache\n"
        "• `/ping` – teste de latência"
    )
    try:
        await update.message.reply_text(texto, parse_mode=ParseMode.MARKDOWN_V2, reply_markup=menu_principal())
    except Exception:
        await update.message.reply_text(texto.replace("*", ""), reply_markup=menu_principal())

async def cmd_meuip(update: Update, context: ContextTypes.DEFAULT_TYPE):
    session = await get_http_session()
    ip = await meu_ip(session)
    geo = await geo_ip(ip, session)
    if "erro" in geo:
        resposta = f"🌐 *Seu IP:* `{ip}`\n\n❌ {geo['erro']}"
    else:
        resposta = formatar_resposta(f"Seu IP: {ip}", geo)
    await update.message.reply_text(resposta, parse_mode=ParseMode.MARKDOWN_V2)

async def cmd_ip(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    if context.args:
        ip = context.args[0]
    else:
        user_states[user_id] = "ip"
        await update.message.reply_text("📝 *Digite o IP:*", parse_mode=ParseMode.MARKDOWN_V2)
        return
    if not ip_valido(ip):
        await update.message.reply_text("❌ IP inválido", parse_mode=ParseMode.MARKDOWN_V2)
        return
    session = await get_http_session()
    geo = await geo_ip(ip, session)
    if "erro" in geo:
        resposta = f"📍 *IP:* `{ip}`\n\n❌ {geo['erro']}"
    else:
        resposta = formatar_resposta(f"IP: {ip}", geo)
    await update.message.reply_text(resposta, parse_mode=ParseMode.MARKDOWN_V2)

async def cmd_cnpj(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    if context.args:
        cnpj = context.args[0]
    else:
        user_states[user_id] = "cnpj"
        await update.message.reply_text("📝 *Digite o CNPJ (apenas números):*", parse_mode=ParseMode.MARKDOWN_V2)
        return
    session = await get_http_session()
    data = await cnpj_info(cnpj, session)
    if "erro" in data:
        resposta = f"🏢 *CNPJ:* `{cnpj}`\n\n❌ {data['erro']}"
    else:
        resposta = formatar_resposta(f"CNPJ: {cnpj}", data)
    await update.message.reply_text(resposta, parse_mode=ParseMode.MARKDOWN_V2)

async def cmd_cpf(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    if context.args:
        cpf = context.args[0]
    else:
        user_states[user_id] = "cpf"
        await update.message.reply_text("📝 *Digite o CPF (apenas números):*", parse_mode=ParseMode.MARKDOWN_V2)
        return
    valido = cpf_valido(cpf)
    status = "✅ VÁLIDO" if valido else "❌ INVÁLIDO"
    resposta = f"👤 *CPF:* `{cpf}`\n\n{status}"
    await update.message.reply_text(resposta, parse_mode=ParseMode.MARKDOWN_V2)

async def cmd_tel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    if context.args:
        numero = context.args[0]
    else:
        user_states[user_id] = "tel"
        await update.message.reply_text("📝 *Digite o telefone (com DDD):*", parse_mode=ParseMode.MARKDOWN_V2)
        return
    session = await get_http_session()
    data = await tel_info(numero, session)
    if "erro" in data:
        resposta = f"📱 *Telefone:* `{numero}`\n\n❌ {data['erro']}"
    else:
        resposta = formatar_resposta(f"Telefone: {numero}", data)
    await update.message.reply_text(resposta, parse_mode=ParseMode.MARKDOWN_V2)

async def cmd_cep(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    if context.args:
        cep = context.args[0]
    else:
        user_states[user_id] = "cep"
        await update.message.reply_text("📝 *Digite o CEP (apenas números):*", parse_mode=ParseMode.MARKDOWN_V2)
        return
    session = await get_http_session()
    data = await cep_info(cep, session)
    if "erro" in data:
        resposta = f"📮 *CEP:* `{cep}`\n\n❌ {data['erro']}"
    else:
        resposta = formatar_resposta(f"CEP: {cep}", data)
    await update.message.reply_text(resposta, parse_mode=ParseMode.MARKDOWN_V2)

async def cmd_bin(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    if context.args:
        bin_num = context.args[0]
    else:
        user_states[user_id] = "bin"
        await update.message.reply_text("📝 *Digite os primeiros 6 dígitos do cartão:*", parse_mode=ParseMode.MARKDOWN_V2)
        return
    session = await get_http_session()
    data = await bin_info(bin_num, session)
    if "erro" in data:
        resposta = f"💳 *BIN:* `{bin_num[:6]}`\n\n❌ {data['erro']}"
    else:
        resposta = formatar_resposta(f"BIN: {bin_num[:6]}", data)
    await update.message.reply_text(resposta, parse_mode=ParseMode.MARKDOWN_V2)

async def cmd_email(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    if context.args:
        email = context.args[0]
    else:
        user_states[user_id] = "email"
        await update.message.reply_text("📝 *Digite o e-mail:*", parse_mode=ParseMode.MARKDOWN_V2)
        return
    session = await get_http_session()
    data = await email_verificar(email, session)
    if "erro" in data:
        resposta = f"✉️ *E-mail:* `{email}`\n\n❌ {data['erro']}"
    else:
        resposta = formatar_resposta(f"E-mail: {email}", data)
    await update.message.reply_text(resposta, parse_mode=ParseMode.MARKDOWN_V2)

async def cmd_nome(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    if context.args:
        nome = " ".join(context.args)
    else:
        user_states[user_id] = "nome"
        await update.message.reply_text("📝 *Digite o nome:*", parse_mode=ParseMode.MARKDOWN_V2)
        return
    session = await get_http_session()
    data = await nome_info(nome, session)
    if "erro" in data:
        resposta = f"👤 *Nome:* `{nome}`\n\n❌ {data['erro']}"
    else:
        resposta = formatar_resposta(f"Nome: {nome}", data)
    await update.message.reply_text(resposta, parse_mode=ParseMode.MARKDOWN_V2)

async def cmd_placa(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    if context.args:
        placa = context.args[0]
    else:
        user_states[user_id] = "placa"
        await update.message.reply_text("📝 *Digite a placa (ex: ABC1234):*", parse_mode=ParseMode.MARKDOWN_V2)
        return
    session = await get_http_session()
    data = await placa_info(placa, session)
    if "erro" in data:
        resposta = f"🚗 *Placa:* `{placa.upper()}`\n\n❌ {data['erro']}"
    else:
        resposta = formatar_resposta(f"Placa: {placa.upper()}", data)
    await update.message.reply_text(resposta, parse_mode=ParseMode.MARKDOWN_V2)

async def cmd_ddd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    if context.args:
        ddd = context.args[0]
    else:
        user_states[user_id] = "ddd"
        await update.message.reply_text("📝 *Digite o DDD (2 dígitos):*", parse_mode=ParseMode.MARKDOWN_V2)
        return
    session = await get_http_session()
    data = await ddd_info(ddd, session)
    if "erro" in data:
        resposta = f"📞 *DDD:* `{ddd}`\n\n❌ {data['erro']}"
    else:
        resposta = formatar_resposta(f"DDD {ddd}", data)
    await update.message.reply_text(resposta, parse_mode=ParseMode.MARKDOWN_V2)

async def cmd_cotacao(update: Update, context: ContextTypes.DEFAULT_TYPE):
    session = await get_http_session()
    data = await cotacao_moedas(session)
    if "erro" in data:
        resposta = f"💱 *Cotações*\n\n❌ {data['erro']}"
    else:
        resposta = formatar_resposta("Cotações", data)
    await update.message.reply_text(resposta, parse_mode=ParseMode.MARKDOWN_V2)

async def cmd_whatsapp(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    if context.args:
        numero = context.args[0]
    else:
        user_states[user_id] = "whatsapp"
        await update.message.reply_text("📝 *Digite o número do WhatsApp (com DDD):*", parse_mode=ParseMode.MARKDOWN_V2)
        return
    data = await whatsapp_valido(numero)
    if "erro" in data:
        resposta = f"📱 *WhatsApp:* `{numero}`\n\n❌ {data['erro']}"
    else:
        resposta = formatar_resposta(f"Número: {numero}", data)
    await update.message.reply_text(resposta, parse_mode=ParseMode.MARKDOWN_V2)

async def cmd_clima(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    if context.args:
        cidade = " ".join(context.args)
    else:
        user_states[user_id] = "clima"
        await update.message.reply_text("📝 *Digite o nome da cidade:*", parse_mode=ParseMode.MARKDOWN_V2)
        return
    session = await get_http_session()
    data = await clima_cidade(cidade, session)
    if "erro" in data:
        resposta = f"⛅ *Clima:* {cidade}\n\n❌ {data['erro']}"
    else:
        resposta = formatar_resposta(f"Clima em {cidade}", data)
    await update.message.reply_text(resposta, parse_mode=ParseMode.MARKDOWN_V2)

async def cmd_feriados(update: Update, context: ContextTypes.DEFAULT_TYPE):
    ano = datetime.now().year
    if context.args:
        try:
            ano = int(context.args[0])
            if ano < 1900 or ano > 2100:
                raise ValueError
        except:
            await update.message.reply_text("❌ Ano inválido (use 4 dígitos)", parse_mode=ParseMode.MARKDOWN_V2)
            return
    session = await get_http_session()
    data = await feriados_nacionais(ano, session)
    if "erro" in data:
        resposta = f"📅 *Feriados {ano}*\n\n❌ {data['erro']}"
    else:
        resposta = formatar_resposta(f"Feriados {ano}", data)
    await update.message.reply_text(resposta, parse_mode=ParseMode.MARKDOWN_V2)

async def cmd_convert(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not context.args:
        await update.message.reply_text("📝 *Uso:* `/convert 100 USD` ou `/convert 50 BRL EUR`", parse_mode=ParseMode.MARKDOWN_V2)
        return
    args = context.args
    try:
        if len(args) == 2:
            valor = float(args[0])
            de = args[1].upper()
            para = "BRL" if de != "BRL" else "USD"
        elif len(args) == 3:
            valor = float(args[0])
            de = args[1].upper()
            para = args[2].upper()
        else:
            raise ValueError
    except:
        await update.message.reply_text("❌ Formato inválido.", parse_mode=ParseMode.MARKDOWN_V2)
        return
    session = await get_http_session()
    resultado = await converter_moeda(valor, de, para, session)
    if resultado is None:
        await update.message.reply_text(f"❌ Não foi possível converter {de} para {para}.", parse_mode=ParseMode.MARKDOWN_V2)
    else:
        await update.message.reply_text(f"💱 {valor:,.2f} {de} = {resultado:,.2f} {para}", parse_mode=ParseMode.MARKDOWN_V2)

async def cmd_btc(update: Update, context: ContextTypes.DEFAULT_TYPE):
    session = await get_http_session()
    data = await cotacao_moedas(session)
    if "erro" in data:
        await update.message.reply_text("❌ Erro ao obter cotação do BTC.")
    else:
        btc = data.get("BTC/BRL", "N/A")
        await update.message.reply_text(f"₿ *Bitcoin (BTC)*: {btc}", parse_mode=ParseMode.MARKDOWN_V2)

async def cmd_eth(update: Update, context: ContextTypes.DEFAULT_TYPE):
    session = await get_http_session()
    cache_key = "cotacao_eth"
    eth = cache.get(cache_key)
    if eth is None:
        try:
            async with session.get("https://economia.awesomeapi.com.br/json/last/ETH-BRL") as resp:
                if resp.status == 200:
                    data = await resp.json()
                    eth = f"R$ {float(data['ETHBRL']['bid']):.2f}"
                    cache.set(cache_key, eth, CACHE_TTL["cotacao"])
                else:
                    eth = None
        except:
            eth = None
    if eth:
        await update.message.reply_text(f"⟠ *Ethereum (ETH)*: {eth}", parse_mode=ParseMode.MARKDOWN_V2)
    else:
        await update.message.reply_text("❌ Erro ao obter cotação do ETH.")

async def cmd_stats(update: Update, context: ContextTypes.DEFAULT_TYPE):
    texto = (
        f"📊 *Estatísticas*\n"
        f"• Cache: {cache.size()} itens\n"
        f"• Usuários aguardando: {len(user_states)}\n"
        f"• Sessão HTTP: {'ativa' if _http_session and not _http_session.closed else 'inativa'}"
    )
    await update.message.reply_text(texto, parse_mode=ParseMode.MARKDOWN_V2)

async def cmd_limpar(update: Update, context: ContextTypes.DEFAULT_TYPE):
    cache.clear()
    await update.message.reply_text("✅ *Cache limpo*", parse_mode=ParseMode.MARKDOWN_V2)

async def cmd_ping(update: Update, context: ContextTypes.DEFAULT_TYPE):
    inicio = datetime.now()
    await update.message.reply_text("🏓 Pong!")
    latencia = (datetime.now() - inicio).total_seconds() * 1000
    await update.message.reply_text(f"⏱️ *Latência:* `{latencia:.0f}ms`", parse_mode=ParseMode.MARKDOWN_V2)

# ========================= HANDLER DE CALLBACK (BOTÕES) =========================
async def callback_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    data = query.data

    if data == "menu_principal":
        await query.edit_message_text("🔍 *Menu Principal*", parse_mode=ParseMode.MARKDOWN_V2, reply_markup=menu_principal())
    elif data == "menu_ip":
        await query.edit_message_text("🌐 *IP*\nUse `/meuip` ou `/ip 8.8.8.8`", parse_mode=ParseMode.MARKDOWN_V2, reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("◀️ Voltar", callback_data="menu_principal")]]))
    elif data == "menu_cpf_cnpj":
        await query.edit_message_text("🏢 *CPF/CNPJ*\nUse `/cpf 123...` ou `/cnpj 12...`", parse_mode=ParseMode.MARKDOWN_V2, reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("◀️ Voltar", callback_data="menu_principal")]]))
    elif data == "menu_tel":
        await query.edit_message_text("📱 *Telefone*\nUse `/tel 11999999999` ou `/whatsapp 11999999999`", parse_mode=ParseMode.MARKDOWN_V2, reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("◀️ Voltar", callback_data="menu_principal")]]))
    elif data == "menu_cep":
        await query.edit_message_text("📮 *CEP*\nUse `/cep 01001000`", parse_mode=ParseMode.MARKDOWN_V2, reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("◀️ Voltar", callback_data="menu_principal")]]))
    elif data == "menu_bin":
        await query.edit_message_text("💳 *BIN*\nUse `/bin 491748`", parse_mode=ParseMode.MARKDOWN_V2, reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("◀️ Voltar", callback_data="menu_principal")]]))
    elif data == "menu_email_nome":
        await query.edit_message_text("✉️ *E-mail / Nome*\nUse `/email email@dom.com` ou `/nome João`", parse_mode=ParseMode.MARKDOWN_V2, reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("◀️ Voltar", callback_data="menu_principal")]]))
    elif data == "menu_placa_ddd":
        await query.edit_message_text("🚗 *Placa / DDD*\nUse `/placa ABC1234` ou `/ddd 11`", parse_mode=ParseMode.MARKDOWN_V2, reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("◀️ Voltar", callback_data="menu_principal")]]))
    elif data == "menu_cambio":
        await query.edit_message_text("💱 *Câmbio*\nUse `/cotacao`, `/convert 100 USD`, `/btc`, `/eth`", parse_mode=ParseMode.MARKDOWN_V2, reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("◀️ Voltar", callback_data="menu_principal")]]))
    elif data == "menu_clima_feriados":
        await query.edit_message_text("⛅ *Clima / Feriados*\nUse `/clima São Paulo` ou `/feriados 2025`", parse_mode=ParseMode.MARKDOWN_V2, reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("◀️ Voltar", callback_data="menu_principal")]]))
    elif data == "menu_stats":
        texto = f"📊 *Stats*\nCache: {cache.size()} itens\nUsuários: {len(user_states)}"
        await query.edit_message_text(texto, parse_mode=ParseMode.MARKDOWN_V2, reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("◀️ Voltar", callback_data="menu_principal")]]))
    elif data == "menu_limpar":
        cache.clear()
        await query.edit_message_text("✅ Cache limpo", parse_mode=ParseMode.MARKDOWN_V2, reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("◀️ Voltar", callback_data="menu_principal")]]))
    elif data == "menu_ping":
        inicio = datetime.now()
        await query.edit_message_text("🏓 Pong!", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("◀️ Voltar", callback_data="menu_principal")]]))
        latencia = (datetime.now() - inicio).total_seconds() * 1000
        await context.bot.send_message(chat_id=update.effective_chat.id, text=f"⏱️ Latência: {latencia:.0f}ms", parse_mode=ParseMode.MARKDOWN_V2)

# ========================= TRATAMENTO DE MENSAGENS (ESTADOS) =========================
async def handle_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    modo = user_states.get(user_id)
    if not modo:
        await update.message.reply_text("🔍 *Menu Principal*", parse_mode=ParseMode.MARKDOWN_V2, reply_markup=menu_principal())
        return

    texto = update.message.text.strip()
    del user_states[user_id]
    session = await get_http_session()

    if modo == "ip":
        if not ip_valido(texto):
            await update.message.reply_text("❌ IP inválido")
            return
        geo = await geo_ip(texto, session)
        resp = formatar_resposta(f"IP: {texto}", geo) if "erro" not in geo else f"❌ {geo['erro']}"
        await update.message.reply_text(resp, parse_mode=ParseMode.MARKDOWN_V2)
    elif modo == "cnpj":
        data = await cnpj_info(texto, session)
        resp = formatar_resposta(f"CNPJ: {texto}", data) if "erro" not in data else f"❌ {data['erro']}"
        await update.message.reply_text(resp, parse_mode=ParseMode.MARKDOWN_V2)
    elif modo == "cpf":
        valido = cpf_valido(texto)
        await update.message.reply_text(f"👤 CPF: {texto}\n{'✅ VÁLIDO' if valido else '❌ INVÁLIDO'}", parse_mode=ParseMode.MARKDOWN_V2)
    elif modo == "tel":
        data = await tel_info(texto, session)
        resp = formatar_resposta(f"Telefone: {texto}", data) if "erro" not in data else f"❌ {data['erro']}"
        await update.message.reply_text(resp, parse_mode=ParseMode.MARKDOWN_V2)
    elif modo == "cep":
        data = await cep_info(texto, session)
        resp = formatar_resposta(f"CEP: {texto}", data) if "erro" not in data else f"❌ {data['erro']}"
        await update.message.reply_text(resp, parse_mode=ParseMode.MARKDOWN_V2)
    elif modo == "bin":
        data = await bin_info(texto, session)
        resp = formatar_resposta(f"BIN: {texto[:6]}", data) if "erro" not in data else f"❌ {data['erro']}"
        await update.message.reply_text(resp, parse_mode=ParseMode.MARKDOWN_V2)
    elif modo == "email":
        data = await email_verificar(texto, session)
        resp = formatar_resposta(f"E-mail: {texto}", data) if "erro" not in data else f"❌ {data['erro']}"
        await update.message.reply_text(resp, parse_mode=ParseMode.MARKDOWN_V2)
    elif modo == "nome":
        data = await nome_info(texto, session)
        resp = formatar_resposta(f"Nome: {texto}", data) if "erro" not in data else f"❌ {data['erro']}"
        await update.message.reply_text(resp, parse_mode=ParseMode.MARKDOWN_V2)
    elif modo == "placa":
        data = await placa_info(texto, session)
        resp = formatar_resposta(f"Placa: {texto.upper()}", data) if "erro" not in data else f"❌ {data['erro']}"
        await update.message.reply_text(resp, parse_mode=ParseMode.MARKDOWN_V2)
    elif modo == "ddd":
        data = await ddd_info(texto, session)
        resp = formatar_resposta(f"DDD {texto}", data) if "erro" not in data else f"❌ {data['erro']}"
        await update.message.reply_text(resp, parse_mode=ParseMode.MARKDOWN_V2)
    elif modo == "whatsapp":
        data = await whatsapp_valido(texto)
        resp = formatar_resposta(f"Número: {texto}", data) if "erro" not in data else f"❌ {data['erro']}"
        await update.message.reply_text(resp, parse_mode=ParseMode.MARKDOWN_V2)
    elif modo == "clima":
        data = await clima_cidade(texto, session)
        resp = formatar_resposta(f"Clima em {texto}", data) if "erro" not in data else f"❌ {data['erro']}"
        await update.message.reply_text(resp, parse_mode=ParseMode.MARKDOWN_V2)
    elif modo == "convert":
        partes = texto.split()
        if len(partes) < 2:
            await update.message.reply_text("Formato: `100 USD` ou `50 BRL EUR`", parse_mode=ParseMode.MARKDOWN_V2)
            return
        try:
            valor = float(partes[0])
            de = partes[1].upper()
            para = partes[2].upper() if len(partes) >= 3 else ("BRL" if de != "BRL" else "USD")
            resultado = await converter_moeda(valor, de, para, session)
            if resultado is None:
                await update.message.reply_text(f"❌ Conversão {de}->{para} não suportada.")
            else:
                await update.message.reply_text(f"💱 {valor:,.2f} {de} = {resultado:,.2f} {para}", parse_mode=ParseMode.MARKDOWN_V2)
        except:
            await update.message.reply_text("❌ Formato inválido.")

# ========================= MAIN =========================
def main():
    app = Application.builder().token(TOKEN).build()

    # Comandos slash
    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CommandHandler("meuip", cmd_meuip))
    app.add_handler(CommandHandler("ip", cmd_ip))
    app.add_handler(CommandHandler("cnpj", cmd_cnpj))
    app.add_handler(CommandHandler("cpf", cmd_cpf))
    app.add_handler(CommandHandler("tel", cmd_tel))
    app.add_handler(CommandHandler("cep", cmd_cep))
    app.add_handler(CommandHandler("bin", cmd_bin))
    app.add_handler(CommandHandler("email", cmd_email))
    app.add_handler(CommandHandler("nome", cmd_nome))
    app.add_handler(CommandHandler("placa", cmd_placa))
    app.add_handler(CommandHandler("ddd", cmd_ddd))
    app.add_handler(CommandHandler("cotacao", cmd_cotacao))
    app.add_handler(CommandHandler("whatsapp", cmd_whatsapp))
    app.add_handler(CommandHandler("clima", cmd_clima))
    app.add_handler(CommandHandler("feriados", cmd_feriados))
    app.add_handler(CommandHandler("convert", cmd_convert))
    app.add_handler(CommandHandler("btc", cmd_btc))
    app.add_handler(CommandHandler("eth", cmd_eth))
    app.add_handler(CommandHandler("stats", cmd_stats))
    app.add_handler(CommandHandler("limpar", cmd_limpar))
    app.add_handler(CommandHandler("ping", cmd_ping))

    # Callback para botões
    app.add_handler(CallbackQueryHandler(callback_handler))

    # Mensagens de texto (estados)
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text))

    # Shutdown
    async def shutdown():
        await close_http_session()
    app.add_handler(CommandHandler("shutdown", lambda u,c: shutdown()))

    logger.info("🚀 Bot iniciado com interface híbrida (comandos + botões).")
    app.run_polling()

if __name__ == "__main__":
    main()