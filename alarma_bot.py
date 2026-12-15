import os
import re
import json
import io
import html
import time
import logging
from PIL import Image, ImageDraw, ImageFont
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    Application,
    CommandHandler,
    CallbackQueryHandler,
    MessageHandler,
    ContextTypes,
    filters,
)

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)

TOKEN = os.environ.get("TOKEN", "")
DATA_FILE = "datos_alarma.json"

# Filtros de moderación automática (contenido sexual, ventas y páginas X)
REGEX_PAGINAS_X_LINKS = re.compile(
    r"(pornhub|xvideos|xnxx|xhamster|redtube|youporn|brazzers|onlyfans|fansly|"
    r"chaturbate|stripchat|camsoda|livejasmin|bongacams|myfreecams|erome|"
    r"simpcity|coomer|t\.me/\+|t\.me/joinchat)",
    re.IGNORECASE,
)

REGEX_CONTENIDO_SEXUAL = re.compile(
    r"\b(porno|pornograf[ií]a|xxx+|sexting|nudes?|pack\s*de\s*fotos|packs?|"
    r"follar|mamada|correrse|orgasmo|masturb\w*|polla|co[ñn]o|verga|pene|"
    r"vagina|tetas|culo|puta|prostit\w*|scort|escort|webcam|camgirl|"
    r"contenido\s*\+?18|nsfw)\b",
    re.IGNORECASE,
)

REGEX_VENTAS = re.compile(
    r"\b(vendo|se\s+vende|en\s+venta|compro|cat[aá]logo|bizum|paypal|"
    r"transferencia|precios?\s+(al|por)\s+priv\w*|contenido\s+vip|"
    r"suscripci[oó]n|gana\s+dinero|cripto|trading|promoci[oó]n\s+de\s+canal)\b",
    re.IGNORECASE,
)

# Detección de intentos de hablar por privado sin autorización
REGEX_PRIVADO_SIN_PERMISO = re.compile(
    r"\b(al\s+priv(ado)?|por\s+priv(ado)?|en\s+priv(ado)?|abre\s+priv(ado)?|"
    r"[aá]breme\s+priv(ado)?|escr[ií]beme\s+(al|por)\s+priv\w*|"
    r"m[aá]ndame\s+(md|dm|priv\w*)|al\s+(md|dm)|por\s+(md|dm)|"
    r"te\s+(escribo|hablo)\s+(al|por)\s+priv\w*|vamos\s+al\s+priv\w*|"
    r"hablamos\s+(por|en)\s+priv\w*|p[aá]same\s+tu\s+n[uú]mero|"
    r"te\s+doy\s+mi\s+n[uú]mero|mi\s+whatsapp|hablamos\s+fuera)\b",
    re.IGNORECASE,
)

ALERTAS = {
    "privado": {
        "nombre": "INFRACCIÓN DE NORMATIVA",
        "subtitulo": "COMUNICACIÓN PRIVADA NO AUTORIZADA",
        "color_rgb": (220, 38, 38),
        "bg_rgb": (32, 10, 12),
        "texto": (
            "🚨 <b>SISTEMA DE ALARMA — INFRACCIÓN DETECTADA</b>\n\n"
            "Se ha registrado un incumplimiento de la normativa interna: "
            "<b>intento o mantenimiento de contacto privado sin autorización de la dirección.</b>\n\n"
            "El incidente ha quedado registrado y notificado a la propietaria del grupo."
        ),
    },
    "normas": {
        "nombre": "ALERTA DE NORMATIVA",
        "subtitulo": "INCUMPLIMIENTO DE REGLAS DE CONVIVENCIA",
        "color_rgb": (234, 88, 12),
        "bg_rgb": (36, 18, 8),
        "texto": (
            "⚠️ <b>SISTEMA DE ALARMA — AVISO DISCIPLINARIO</b>\n\n"
            "Se ha detectado una conducta contraria a las normas establecidas en el grupo. "
            "Consulten /rules para revisar la normativa vigente.\n\n"
            "La dirección está supervisando la actividad."
        ),
    },
    "grave": {
        "nombre": "ALERTA MÁXIMA — LUZ ROJA",
        "subtitulo": "SANCIÓN GRAVE EN CURSO",
        "color_rgb": (185, 28, 28),
        "bg_rgb": (24, 6, 8),
        "texto": (
            "🔴 <b>SISTEMA DE ALARMA — ALERTA MÁXIMA ACTIVADA</b>\n\n"
            "Se ha superado un límite grave establecido por la normativa de la edición. "
            "Todas las acciones quedan registradas para su resolución inmediata."
        ),
    },
}


def cargar_datos():
    if os.path.exists(DATA_FILE):
        try:
            with open(DATA_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {
        "owner_id": None,
        "group_id": None,
        "group_title": "Sin vincular",
        "alarma_encendida": True,
        "rules_text": (
            "📋 <b>NORMATIVA OFICIAL</b>\n\n"
            "1. Prohibido hablar por privado sin autorización expresa.\n"
            "2. Obligatorio mantener foto de perfil y presentarse al ingresar.\n"
            "3. Prohibido el spam, ventas, enlaces externos o contenido sexual.\n"
            "4. Respeto absoluto a la dirección y a los participantes."
        ),
        "rules_photo": None,
        "permisos_privado": [],
        "esperando_rules": False,
        "cooldowns": {},
        "stats": {"alertas_emitidas": 0, "mensajes_borrados": 0},
    }


def guardar_datos(datos):
    with open(DATA_FILE, "w", encoding="utf-8") as f:
        json.dump(datos, f, ensure_ascii=False, indent=2)


async def obtener_id_creadora_grupo(context: ContextTypes.DEFAULT_TYPE, chat_id: int):
    try:
        admins = await context.bot.get_chat_administrators(chat_id)
        for admin in admins:
            if admin.status == "creator":
                return admin.user.id
    except Exception as e:
        logging.warning(f"No se pudo obtener la propietaria del grupo {chat_id}: {e}")
    return None


async def es_propietaria_grupo(
    context: ContextTypes.DEFAULT_TYPE,
    datos: dict,
    user,
    chat=None,
    message=None,
) -> bool:
    grupo_id = chat.id if (chat and chat.type in ("group", "supergroup")) else datos.get("group_id")
    if not grupo_id:
        return False

    # Si la propietaria del grupo envía un mensaje como administradora anónima
    if message and message.sender_chat and message.sender_chat.id == grupo_id:
        creadora_id = await obtener_id_creadora_grupo(context, grupo_id)
        if creadora_id and datos.get("owner_id") != creadora_id:
            datos["owner_id"] = creadora_id
            guardar_datos(datos)
        return True

    if not user:
        return False

    # Verificación directa en Telegram del rango "creator" (Propietaria del grupo)
    try:
        miembro = await context.bot.get_chat_member(grupo_id, user.id)
        if miembro.status == "creator":
            if datos.get("owner_id") != user.id:
                datos["owner_id"] = user.id
                guardar_datos(datos)
            return True
        return False
    except Exception as e:
        logging.warning(f"Error verificando propietaria del grupo: {e}")
        return datos.get("owner_id") is not None and user.id == datos.get("owner_id")


def cargar_fuente(tamano: int):
    rutas = [
        "/usr/share/fonts/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    ]
    for r in rutas:
        if os.path.exists(r):
            return ImageFont.truetype(r, tamano)
    try:
        return ImageFont.load_default(size=tamano)
    except TypeError:
        return ImageFont.load_default()


def generar_tarjeta_seria(tipo_key: str) -> io.BytesIO:
    info = ALERTAS[tipo_key]
    w, h = 920, 480
    img = Image.new("RGB", (w, h), info["bg_rgb"])
    draw = ImageDraw.Draw(img)

    c_main = info["color_rgb"]
    draw.rectangle([16, 16, w - 16, h - 16], outline=c_main, width=6)
    draw.rectangle([28, 28, w - 28, h - 28], outline=(180, 180, 185), width=2)

    cx, cy = w // 2, 165
    for radio, factor in [(115, 0.20), (88, 0.42), (62, 0.70), (42, 1.0)]:
        col = tuple(
            min(255, int(v * factor + info["bg_rgb"][i] * (1 - factor)))
            for i, v in enumerate(c_main)
        )
        draw.ellipse([cx - radio, cy - radio, cx + radio, cy + radio], fill=col)

    draw.rectangle([cx - 56, cy + 36, cx + 56, cy + 62], fill=(24, 24, 28), outline=(190, 190, 195), width=2)

    f_top = cargar_fuente(22)
    f_big = cargar_fuente(40)
    f_sub = cargar_fuente(23)
    f_foot = cargar_fuente(19)

    draw.text((cx, 56), "SISTEMA DE VIGILANCIA Y CONTROL", fill=(210, 210, 215), font=f_top, anchor="mm")
    draw.text((cx, 295), info["nombre"], fill=c_main, font=f_big, anchor="mm")
    draw.text((cx, 350), info["subtitulo"], fill=(245, 245, 245), font=f_sub, anchor="mm")
    draw.text((cx, 422), "DIRECCIÓN DEL GRUPO  •  REGISTRO OFICIAL DE INCIDENCIAS", fill=(165, 165, 170), font=f_foot, anchor="mm")

    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=92)
    buf.seek(0)
    return buf


def panel_propietaria(datos: dict) -> InlineKeyboardMarkup:
    encendida = datos.get("alarma_encendida", True)
    btn_estado = (
        InlineKeyboardButton("⚫ Apagar Alarma", callback_data="cmd_apagar")
        if encendida
        else InlineKeyboardButton("🔴 Encender Alarma", callback_data="cmd_encender")
    )
    return InlineKeyboardMarkup([
        [btn_estado],
        [InlineKeyboardButton("🚨 Alarma: Privado sin permiso", callback_data="sonar_privado")],
        [InlineKeyboardButton("⚠️ Alarma: Incumplimiento normas", callback_data="sonar_normas")],
        [InlineKeyboardButton("🔴 Alarma: Infracción Grave", callback_data="sonar_grave")],
        [InlineKeyboardButton("📋 Configurar /rules (Texto o Foto)", callback_data="cfg_rules")],
        [InlineKeyboardButton("📊 Registro de Seguridad", callback_data="ver_stats")],
    ])


async def disparar_alarma(context: ContextTypes.DEFAULT_TYPE, datos: dict, tipo_key: str, chat_id: int):
    info = ALERTAS[tipo_key]
    datos["stats"]["alertas_emitidas"] = datos["stats"].get("alertas_emitidas", 0) + 1
    guardar_datos(datos)

    imagen = generar_tarjeta_seria(tipo_key)
    await context.bot.send_photo(
        chat_id=chat_id,
        photo=imagen,
        caption=info["texto"],
        parse_mode="HTML",
    )


async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    datos = cargar_datos()
    user = update.effective_user
    chat = update.effective_chat
    msg = update.effective_message

    # Si aún no hay grupo vinculado y alguien escribe /start en privado, no se asigna propietario
    if chat.type == "private" and not datos.get("group_id"):
        await msg.reply_text(
            "🛡️ <b>Sistema de Alarma</b>\n\n"
            "Para activar el control, la <b>propietaria del grupo</b> debe añadir este bot como administrador en el grupo y escribir <code>/start</code> dentro de él.",
            parse_mode="HTML",
        )
        return

    if not await es_propietaria_grupo(context, datos, user, chat=chat, message=msg):
        return

    if chat.type in ("group", "supergroup"):
        creadora_id = await obtener_id_creadora_grupo(context, chat.id)
        datos["group_id"] = chat.id
        datos["group_title"] = chat.title or "Grupo Principal"
        if creadora_id:
            datos["owner_id"] = creadora_id
        guardar_datos(datos)

        try:
            await msg.delete()
        except Exception:
            pass

        destino_privado = datos.get("owner_id") or (user.id if user else None)
        if destino_privado:
            estado_txt = "ACTIVADA 🔴" if datos.get("alarma_encendida", True) else "DESACTIVADA ⚫"
            await context.bot.send_message(
                chat_id=destino_privado,
                text=(
                    f"🛡️ <b>Panel de Control — Propietaria del Grupo</b>\n\n"
                    f"• Grupo vinculado: <b>{html.escape(datos['group_title'])}</b>\n"
                    f"• Estado de la alarma: <b>{estado_txt}</b>\n\n"
                    f"Control exclusivo de la propietaria:"
                ),
                reply_markup=panel_propietaria(datos),
                parse_mode="HTML",
            )
        return

    estado_txt = "ACTIVADA 🔴" if datos.get("alarma_encendida", True) else "DESACTIVADA ⚫"
    await msg.reply_text(
        f"🛡️ <b>Panel de Control — Propietaria del Grupo</b>\n\n"
        f"• Grupo vinculado: <b>{html.escape(datos.get('group_title', 'Sin vincular'))}</b>\n"
        f"• Estado de la alarma: <b>{estado_txt}</b>\n\n"
        f"<i>Comandos: /encender, /apagar, /setrules, /rules, /permiso, /quitarpermiso</i>",
        reply_markup=panel_propietaria(datos),
        parse_mode="HTML",
    )


async def cmd_encender(update: Update, context: ContextTypes.DEFAULT_TYPE):
    datos = cargar_datos()
    user = update.effective_user
    chat = update.effective_chat
    msg = update.effective_message

    if not await es_propietaria_grupo(context, datos, user, chat=chat, message=msg):
        return

    datos["alarma_encendida"] = True
    if chat.type in ("group", "supergroup"):
        datos["group_id"] = chat.id
        datos["group_title"] = chat.title or datos.get("group_title", "Grupo Principal")
        try:
            await msg.delete()
        except Exception:
            pass
    guardar_datos(datos)

    destino = datos.get("group_id") or chat.id
    await context.bot.send_message(
        chat_id=destino,
        text="🔴 <b>SISTEMA DE ALARMA ACTIVADO</b>\n\nLa vigilancia de normativa y detección de infracciones está operativa.",
        parse_mode="HTML",
    )
    if chat.type == "private" and datos.get("group_id"):
        await msg.reply_text("🔴 Alarma encendida correctamente en el grupo.")


async def cmd_apagar(update: Update, context: ContextTypes.DEFAULT_TYPE):
    datos = cargar_datos()
    user = update.effective_user
    chat = update.effective_chat
    msg = update.effective_message

    if not await es_propietaria_grupo(context, datos, user, chat=chat, message=msg):
        return

    datos["alarma_encendida"] = False
    if chat.type in ("group", "supergroup"):
        datos["group_id"] = chat.id
        try:
            await msg.delete()
        except Exception:
            pass
    guardar_datos(datos)

    destino = datos.get("group_id") or chat.id
    await context.bot.send_message(
        chat_id=destino,
        text="⚫ <b>SISTEMA DE ALARMA DESACTIVADO</b>\n\nLas alertas automáticas por infracción han quedado desactivadas por orden de la propietaria.",
        parse_mode="HTML",
    )
    if chat.type == "private" and datos.get("group_id"):
        await msg.reply_text("⚫ Alarma apagada correctamente en el grupo.")


async def cmd_rules(update: Update, context: ContextTypes.DEFAULT_TYPE):
    datos = cargar_datos()
    foto = datos.get("rules_photo")
    texto = datos.get("rules_text") or ""

    if foto:
        await update.effective_message.reply_photo(
            photo=foto,
            caption=texto if texto else None,
            parse_mode="HTML" if texto else None,
        )
    elif texto:
        await update.effective_message.reply_text(texto, parse_mode="HTML")
    else:
        await update.effective_message.reply_text("📋 La normativa aún no ha sido establecida por la propietaria.")


async def cmd_setrules(update: Update, context: ContextTypes.DEFAULT_TYPE):
    datos = cargar_datos()
    user = update.effective_user
    chat = update.effective_chat
    msg = update.effective_message

    if not await es_propietaria_grupo(context, datos, user, chat=chat, message=msg):
        return

    # Caso 1: Envía una foto con /setrules en el pie de foto
    if msg.photo:
        raw = msg.caption or ""
        texto_limpio = re.sub(r"^/setrules(@\w+)?\s*", "", raw, flags=re.IGNORECASE).strip()
        datos["rules_photo"] = msg.photo[-1].file_id
        datos["rules_text"] = texto_limpio
        datos["esperando_rules"] = False
        guardar_datos(datos)
        await msg.reply_text("✅ Normativa actualizada con foto. Usa /rules para comprobarla.")
        return

    # Caso 2: Responde a una foto o mensaje de texto con /setrules
    if msg.reply_to_message:
        rep = msg.reply_to_message
        extra = " ".join(context.args).strip() if context.args else ""
        if rep.photo:
            datos["rules_photo"] = rep.photo[-1].file_id
            datos["rules_text"] = extra or rep.caption or ""
            datos["esperando_rules"] = False
            guardar_datos(datos)
            await msg.reply_text("✅ Normativa actualizada con la imagen seleccionada. Usa /rules para comprobarla.")
            return
        elif rep.text:
            datos["rules_photo"] = None
            datos["rules_text"] = rep.text
            datos["esperando_rules"] = False
            guardar_datos(datos)
            await msg.reply_text("✅ Normativa de texto actualizada. Usa /rules para comprobarla.")
            return

    # Caso 3: /setrules seguido directamente del texto
    if context.args:
        texto_nuevo = msg.text.partition(" ")[2].strip()
        datos["rules_photo"] = None
        datos["rules_text"] = texto_nuevo
        datos["esperando_rules"] = False
        guardar_datos(datos)
        await msg.reply_text("✅ Normativa de texto guardada. Usa /rules para comprobarla.")
        return

    # Caso 4: Solo escribió /setrules -> espera su siguiente mensaje con texto o foto
    datos["esperando_rules"] = True
    guardar_datos(datos)
    await msg.reply_text(
        "📋 Envía ahora el <b>texto</b> o la <b>foto</b> (con o sin texto) que deseas establecer como /rules:",
        parse_mode="HTML",
    )


async def cmd_permiso(update: Update, context: ContextTypes.DEFAULT_TYPE):
    datos = cargar_datos()
    msg = update.effective_message
    if not await es_propietaria_grupo(context, datos, update.effective_user, chat=update.effective_chat, message=msg):
        return

    if not msg.reply_to_message or not msg.reply_to_message.from_user:
        await msg.reply_text("Responde al mensaje del participante con /permiso para autorizarle hablar por privado sin que salte la alarma.")
        return

    objetivo = msg.reply_to_message.from_user
    permisos = datos.setdefault("permisos_privado", [])
    if objetivo.id not in permisos:
        permisos.append(objetivo.id)
        guardar_datos(datos)
    await msg.reply_text(f"✅ Autorización temporal concedida a <b>{html.escape(objetivo.first_name)}</b>.", parse_mode="HTML")


async def cmd_quitarpermiso(update: Update, context: ContextTypes.DEFAULT_TYPE):
    datos = cargar_datos()
    msg = update.effective_message
    if not await es_propietaria_grupo(context, datos, update.effective_user, chat=update.effective_chat, message=msg):
        return

    if not msg.reply_to_message or not msg.reply_to_message.from_user:
        await msg.reply_text("Responde al mensaje del participante con /quitarpermiso para retirar su autorización.")
        return

    objetivo = msg.reply_to_message.from_user
    permisos = datos.setdefault("permisos_privado", [])
    if objetivo.id in permisos:
        permisos.remove(objetivo.id)
        guardar_datos(datos)
    await msg.reply_text(f"🔒 Autorización retirada a <b>{html.escape(objetivo.first_name)}</b>.", parse_mode="HTML")


async def botones_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    datos = cargar_datos()

    if not await es_propietaria_grupo(context, datos, query.from_user, chat=query.message.chat):
        await query.answer("Acceso denegado. Solo la propietaria del grupo controla este sistema.", show_alert=True)
        return

    data = query.data
    grupo = datos.get("group_id")

    if data in ("cmd_encender", "cmd_apagar"):
        datos["alarma_encendida"] = data == "cmd_encender"
        guardar_datos(datos)
        estado_txt = "ACTIVADA 🔴" if datos["alarma_encendida"] else "DESACTIVADA ⚫"
        await query.answer(f"Alarma {estado_txt}")
        if grupo:
            aviso = (
                "🔴 <b>SISTEMA DE ALARMA ACTIVADO</b>\n\nLa vigilancia de normativa y detección de infracciones está operativa."
                if datos["alarma_encendida"]
                else "⚫ <b>SISTEMA DE ALARMA DESACTIVADO</b>\n\nLas alertas automáticas han quedado desactivadas por orden de la propietaria."
            )
            await context.bot.send_message(chat_id=grupo, text=aviso, parse_mode="HTML")
        await query.edit_message_text(
            f"🛡️ <b>Panel de Control — Propietaria del Grupo</b>\n\n"
            f"• Grupo vinculado: <b>{html.escape(datos.get('group_title', 'Sin vincular'))}</b>\n"
            f"• Estado de la alarma: <b>{estado_txt}</b>",
            reply_markup=panel_propietaria(datos),
            parse_mode="HTML",
        )

    elif data.startswith("sonar_"):
        if not grupo:
            await query.answer("Escribe /start dentro del grupo primero para vincularlo.", show_alert=True)
            return
        tipo = data.replace("sonar_", "")
        await query.answer("Emitiendo alerta oficial en el grupo...")
        await disparar_alarma(context, datos, tipo, grupo)

    elif data == "cfg_rules":
        datos["esperando_rules"] = True
        guardar_datos(datos)
        await query.answer()
        await query.message.reply_text(
            "📋 Envía ahora en este chat el <b>texto</b> o la <b>foto</b> (puedes incluir texto en la foto) que aparecerá al usar /rules:",
            parse_mode="HTML",
        )

    elif data == "ver_stats":
        st = datos.get("stats", {})
        await query.answer()
        await query.message.reply_text(
            f"📊 <b>Registro de Seguridad</b>\n\n"
            f"• Alertas de infracción emitidas: <b>{st.get('alertas_emitidas', 0)}</b>\n"
            f"• Mensajes prohibidos eliminados: <b>{st.get('mensajes_borrados', 0)}</b>\n"
            f"• Usuarios con permiso de privado: <b>{len(datos.get('permisos_privado', []))}</b>",
            parse_mode="HTML",
        )


def contiene_contenido_prohibido(texto: str) -> str:
    if not texto:
        return ""
    if REGEX_PAGINAS_X_LINKS.search(texto):
        return "enlaces externos no autorizados o páginas para adultos"
    if REGEX_CONTENIDO_SEXUAL.search(texto):
        return "contenido sexual explícito"
    if REGEX_VENTAS.search(texto):
        return "actividad comercial o ventas no permitidas"
    return ""


async def procesar_mensaje_grupo(message, context: ContextTypes.DEFAULT_TYPE, datos: dict):
    if not message:
        return

    user = message.from_user
    if user and user.is_bot and not message.sender_chat:
        return

    # La propietaria del grupo (normal o anónima) queda exenta de bloqueos
    if await es_propietaria_grupo(context, datos, user, chat=message.chat, message=message):
        return

    contenido = f"{message.text or ''} {message.caption or ''}".strip()
    if not contenido:
        return

    # 1. Moderación automática estricta (contenido sexual, ventas, páginas X)
    motivo_borrado = contiene_contenido_prohibido(contenido)
    if motivo_borrado:
        try:
            await message.delete()
            datos["stats"]["mensajes_borrados"] = datos["stats"].get("mensajes_borrados", 0) + 1
            guardar_datos(datos)
            await context.bot.send_message(
                chat_id=message.chat.id,
                text=(
                    f"🚫 <b>Mensaje eliminado por moderación automática</b>\n"
                    f"Motivo: <i>{motivo_borrado}</i>. Consulta /rules."
                ),
                parse_mode="HTML",
            )
        except Exception as e:
            logging.warning(f"No se pudo borrar mensaje prohibido: {e}")
        return

    # 2. Vigilancia de infracciones de normativa (solo si la alarma está encendida)
    if not datos.get("alarma_encendida", True):
        return

    if user and user.id in datos.get("permisos_privado", []):
        return

    if REGEX_PRIVADO_SIN_PERMISO.search(contenido):
        ahora = time.time()
        uid_key = str(user.id) if user else "anon"
        ultimo = datos.get("cooldowns", {}).get(uid_key, 0)
        if ahora - ultimo < 30:
            return
        datos.setdefault("cooldowns", {})[uid_key] = ahora
        datos["group_id"] = message.chat.id
        await disparar_alarma(context, datos, "privado", message.chat.id)

        # Enviar prueba privada exclusiva a la propietaria del grupo
        creadora_id = await obtener_id_creadora_grupo(context, message.chat.id) or datos.get("owner_id")
        if creadora_id and user:
            alias = f"@{user.username}" if user.username else f"ID: {user.id}"
            await context.bot.send_message(
                chat_id=creadora_id,
                text=(
                    f"🔎 <b>Reporte de Infracción (Solo Propietaria del Grupo)</b>\n\n"
                    f"• Participante: <b>{html.escape(user.first_name)}</b> ({html.escape(alias)})\n"
                    f"• Motivo: Intento de comunicación privada sin permiso\n"
                    f"• Mensaje detectado: <i>«{html.escape(contenido[:300])}»</i>"
                ),
                parse_mode="HTML",
            )


async def on_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    datos = cargar_datos()
    msg = update.effective_message
    chat = update.effective_chat
    user = update.effective_user

    if not msg:
        return

    # Configuración de /rules en privado por la propietaria del grupo
    if chat.type == "private" and datos.get("esperando_rules"):
        if await es_propietaria_grupo(context, datos, user, chat=chat):
            if msg.photo:
                datos["rules_photo"] = msg.photo[-1].file_id
                datos["rules_text"] = msg.caption or ""
                datos["esperando_rules"] = False
                guardar_datos(datos)
                await msg.reply_text("✅ Normativa actualizada con foto. Ya puedes probar /rules en el grupo.")
                return
            elif msg.text and not msg.text.startswith("/"):
                datos["rules_photo"] = None
                datos["rules_text"] = msg.text
                datos["esperando_rules"] = False
                guardar_datos(datos)
                await msg.reply_text("✅ Normativa actualizada con texto. Ya puedes probar /rules en el grupo.")
                return

    if chat.type in ("group", "supergroup"):
        await procesar_mensaje_grupo(msg, context, datos)


async def on_edited_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    datos = cargar_datos()
    msg = update.edited_message
    if msg and msg.chat.type in ("group", "supergroup"):
        await procesar_mensaje_grupo(msg, context, datos)


def main():
    if not TOKEN:
        raise ValueError("Falta la variable de entorno TOKEN")
    app = Application.builder().token(TOKEN).build()
    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CommandHandler("encender", cmd_encender))
    app.add_handler(CommandHandler("apagar", cmd_apagar))
    app.add_handler(CommandHandler("rules", cmd_rules))
    app.add_handler(CommandHandler("setrules", cmd_setrules))
    app.add_handler(CommandHandler("permiso", cmd_permiso))
    app.add_handler(CommandHandler("quitarpermiso", cmd_quitarpermiso))
    app.add_handler(CallbackQueryHandler(botones_callback))
    app.add_handler(MessageHandler((filters.TEXT | filters.PHOTO | filters.CAPTION) & ~filters.COMMAND, on_message))
    app.add_handler(MessageHandler(filters.UpdateType.EDITED_MESSAGE, on_edited_message))
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
