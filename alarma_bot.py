import os
import json
import io
import time
import random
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
OWNER_ENV = os.environ.get("OWNER_ID", "")
DATA_FILE = "datos_alarma.json"

NIVELES = {
    "verde": {
        "nombre": "LUZ VERDE",
        "emoji": "🟢",
        "color_rgb": (34, 197, 94),
        "bg_rgb": (10, 35, 22),
        "titulo": "PRIMERA TENTACIÓN DETECTADA",
        "texto": "🟢 <b>¡SUENA LA ALARMA! SE ENCIENDE LA LUZ VERDE</b> 🟢\n\nAlguien en las villas ha empezado a jugar con fuego: miradas cómplices, acercamientos y primeras chispas.\n\n<i>¿Quién estará cruzando la primera línea?</i> 👀🔥",
    },
    "azul": {
        "nombre": "LUZ AZUL",
        "emoji": "🔵",
        "color_rgb": (59, 130, 246),
        "bg_rgb": (12, 24, 48),
        "titulo": "SUBE LA TEMPERATURA",
        "texto": "🔵 <b>¡SUENA LA ALARMA! SE ENCIENDE LA LUZ AZUL</b> 🔵\n\nLos juegos, los bailes pegados y las confidencias nocturnas acaban de disparar la sirena.\n\n<i>La lealtad empieza a tambalearse en La Isla...</i> 💃🕺",
    },
    "amarilla": {
        "nombre": "LUZ AMARILLA",
        "emoji": "🟡",
        "color_rgb": (234, 179, 8),
        "bg_rgb": (42, 34, 10),
        "titulo": "LÍMITE REBASADO",
        "texto": "🟡 <b>¡ATENCIÓN! SE ENCIENDE LA LUZ AMARILLA</b> 🟡\n\nAlguien acaba de cruzar un límite importante con su tentación. Hay imágenes que van a doler mucho en la próxima hoguera.\n\n<i>Todo queda grabado...</i> 🎥⚠️",
    },
    "naranja": {
        "nombre": "LUZ NARANJA",
        "emoji": "🟠",
        "color_rgb": (249, 115, 22),
        "bg_rgb": (46, 22, 10),
        "titulo": "ALERTA MÁXIMA EN LA VILLA",
        "texto": "🟠 <b>¡SALTA LA SIRENA! LUZ NARANJA ENCENDIDA</b> 🟠\n\nLa complicidad se ha ido de las manos. Un participante ha caído de lleno en la tentación.\n\n<i>Prepárense porque la hoguera va a arder...</i> 🔥💔",
    },
    "roja": {
        "nombre": "LUZ ROJA",
        "emoji": "🔴",
        "color_rgb": (239, 68, 68),
        "bg_rgb": (50, 10, 14),
        "titulo": "LÍMITE MÁXIMO SUPERADO",
        "texto": "🔴🚨 <b>¡EMERGENCIA EN LA ISLA! LUZ ROJA ACTIVADA</b> 🚨🔴\n\nSe ha superado el límite más grave de toda la edición. Nada volverá a ser igual tras lo que acaba de ocurrir.\n\n<i>Sandra ya tiene las imágenes listas...</i> 💥🔥",
    },
    "misterio": {
        "nombre": "SIRENA MISTERIOSA",
        "emoji": "🚨",
        "color_rgb": (168, 85, 247),
        "bg_rgb": (30, 12, 46),
        "titulo": "LA LUZ DE LA TENTACIÓN",
        "texto": "🚨 <b>¡SUENA LA ALARMA EN LA ISLA!</b> 🚨\n\nAlguien ha olvidado por completo que tiene pareja fuera... o dentro de la otra villa.\n\n<i>Miren a su alrededor, porque el culpable está entre ustedes.</i> 👀🍎",
    },
}

PALABRAS_TENTACION = [
    "beso", "besar", "besando", "dormir juntos", "cama", "infiel",
    "me gustas", "tentación", "tentacion", "secreto", "soltero",
    "soltera", "cita privada", "guapo", "guapa", "enamor", "celos"
]


def cargar_datos():
    if os.path.exists(DATA_FILE):
        try:
            with open(DATA_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {
        "owner_id": int(OWNER_ENV) if OWNER_ENV.isdigit() else None,
        "admins": [],
        "group_id": None,
        "group_title": "Sin vincular",
        "auto_mode": False,
        "last_auto": 0,
        "historial": {"verde": 0, "azul": 0, "amarilla": 0, "naranja": 0, "roja": 0, "misterio": 0},
    }


def guardar_datos(datos):
    with open(DATA_FILE, "w", encoding="utf-8") as f:
        json.dump(datos, f, ensure_ascii=False, indent=2)


def es_autorizado(user_id, datos):
    if datos["owner_id"] is None:
        return True
    return user_id == datos["owner_id"] or user_id in datos.get("admins", [])


def cargar_fuente(tamano):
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


def generar_tarjeta_alarma(nivel_key):
    info = NIVELES[nivel_key]
    w, h = 900, 520
    img = Image.new("RGB", (w, h), info["bg_rgb"])
    draw = ImageDraw.Draw(img)

    c_main = info["color_rgb"]
    # Marco exterior brillante
    draw.rectangle([18, 18, w - 18, h - 18], outline=c_main, width=6)
    draw.rectangle([30, 30, w - 30, h - 30], outline=(220, 220, 220), width=2)

    # Halo y foco central de la sirena
    cx, cy = w // 2, 185
    for radio, factor in [(135, 0.22), (105, 0.40), (78, 0.65), (54, 1.0)]:
        col = tuple(min(255, int(v * factor + info["bg_rgb"][i] * (1 - factor))) for i, v in enumerate(c_main))
        draw.ellipse([cx - radio, cy - radio, cx + radio, cy + radio], fill=col)

    # Base de la sirena
    draw.rounded_rectangle([cx - 62, cy + 45, cx + 62, cy + 75], radius=10, fill=(30, 30, 35), outline=(200, 200, 200), width=2)

    f_sub = cargar_fuente(24)
    f_big = cargar_fuente(46)
    f_tag = cargar_fuente(22)

    draw.text((cx, 62), "LA ISLA DE LAS TENTACIONES", fill=(235, 235, 235), font=f_sub, anchor="mm")
    draw.text((cx, 325), info["nombre"], fill=c_main, font=f_big, anchor="mm")
    draw.text((cx, 385), info["titulo"], fill=(255, 255, 255), font=f_sub, anchor="mm")
    draw.text((cx, 455), "TODO QUEDA GRABADO  •  LA ALARMA HA SONADO", fill=(190, 190, 190), font=f_tag, anchor="mm")

    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=92)
    buf.seek(0)
    return buf


def menu_principal(datos):
    estado_auto = "ON 🟢" if datos.get("auto_mode") else "OFF 🔴"
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("🟢 Luz Verde", callback_data="sonar_verde"),
            InlineKeyboardButton("🔵 Luz Azul", callback_data="sonar_azul"),
        ],
        [
            InlineKeyboardButton("🟡 Luz Amarilla", callback_data="sonar_amarilla"),
            InlineKeyboardButton("🟠 Luz Naranja", callback_data="sonar_naranja"),
        ],
        [
            InlineKeyboardButton("🔴 Luz Roja", callback_data="sonar_roja"),
            InlineKeyboardButton("🚨 Misteriosa", callback_data="sonar_misterio"),
        ],
        [
            InlineKeyboardButton(f"🤖 Modo Auto: {estado_auto}", callback_data="toggle_auto"),
            InlineKeyboardButton("📊 Historial", callback_data="ver_historial"),
        ],
    ])


async def enviar_alarma_al_grupo(context: ContextTypes.DEFAULT_TYPE, datos: dict, nivel_key: str, chat_fallback: int):
    destino = datos.get("group_id") or chat_fallback
    info = NIVELES[nivel_key]
    datos["historial"][nivel_key] = datos["historial"].get(nivel_key, 0) + 1
    guardar_datos(datos)

    imagen = generar_tarjeta_alarma(nivel_key)
    await context.bot.send_photo(
        chat_id=destino,
        photo=imagen,
        caption=info["texto"],
        parse_mode="HTML",
    )


async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    datos = cargar_datos()
    user = update.effective_user
    chat = update.effective_chat

    if datos["owner_id"] is None:
        datos["owner_id"] = user.id
        guardar_datos(datos)

    if not es_autorizado(user.id, datos):
        return

    # Si se ejecuta en un grupo, lo vincula automáticamente para poder activar alarmas en secreto desde el privado
    if chat.type in ("group", "supergroup"):
        datos["group_id"] = chat.id
        datos["group_title"] = chat.title or "Grupo de La Isla"
        guardar_datos(datos)
        try:
            await update.message.delete()
        except Exception:
            pass
        await context.bot.send_message(
            chat_id=user.id,
            text=(
                f"🚨 <b>Panel de La Luz de la Tentación</b>\n\n"
                f"✅ Grupo vinculado: <b>{datos['group_title']}</b>\n"
                f"Pulsa cualquier luz aquí en privado y sonará al instante en el grupo sin que nadie sepa quién la activó:"
            ),
            reply_markup=menu_principal(datos),
            parse_mode="HTML",
        )
        return

    await update.message.reply_text(
        f"🚨 <b>Panel de La Luz de la Tentación</b>\n\n"
        f"🌴 Grupo destino: <b>{datos.get('group_title', 'Sin vincular')}</b>\n"
        f"<i>(Si aún dice Sin vincular, escribe /start una vez dentro del grupo)</i>\n\n"
        f"Elige qué luz quieres hacer sonar:",
        reply_markup=menu_principal(datos),
        parse_mode="HTML",
    )


async def botones_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    datos = cargar_datos()

    if not es_autorizado(query.from_user.id, datos):
        await query.answer("Solo la propietaria puede activar la alarma.", show_alert=True)
        return

    data = query.data

    if data.startswith("sonar_"):
        nivel = data.replace("sonar_", "")
        if not datos.get("group_id") and query.message.chat.type == "private":
            await query.answer("Primero escribe /start dentro del grupo para vincularlo.", show_alert=True)
            return
        await query.answer(f"¡Activando {NIVELES[nivel]['nombre']}!")
        await enviar_alarma_al_grupo(context, datos, nivel, query.message.chat.id)

    elif data == "toggle_auto":
        datos["auto_mode"] = not datos.get("auto_mode", False)
        guardar_datos(datos)
        estado = "activado" if datos["auto_mode"] else "desactivado"
        await query.answer(f"Modo automático {estado}.")
        await query.edit_message_reply_markup(reply_markup=menu_principal(datos))

    elif data == "ver_historial":
        h = datos.get("historial", {})
        resumen = (
            f"📊 <b>Veces que ha sonado la alarma:</b>\n\n"
            f"🟢 Luz Verde: <b>{h.get('verde', 0)}</b>\n"
            f"🔵 Luz Azul: <b>{h.get('azul', 0)}</b>\n"
            f"🟡 Luz Amarilla: <b>{h.get('amarilla', 0)}</b>\n"
            f"🟠 Luz Naranja: <b>{h.get('naranja', 0)}</b>\n"
            f"🔴 Luz Roja: <b>{h.get('roja', 0)}</b>\n"
            f"🚨 Misteriosa: <b>{h.get('misterio', 0)}</b>"
        )
        await query.answer()
        await query.message.reply_text(resumen, parse_mode="HTML")


async def vigilar_mensajes(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message or not update.message.text:
        return
    if update.effective_chat.type not in ("group", "supergroup"):
        return

    datos = cargar_datos()
    if not datos.get("auto_mode"):
        return

    # Cooldown de 30 minutos para no saturar el chat
    ahora = time.time()
    if ahora - datos.get("last_auto", 0) < 1800:
        return

    texto = update.message.text.lower()
    if any(p in texto for p in PALABRAS_TENTACION):
        datos["group_id"] = update.effective_chat.id
        datos["last_auto"] = ahora
        nivel_auto = random.choice(["verde", "azul", "amarilla", "misterio"])
        await enviar_alarma_al_grupo(context, datos, nivel_auto, update.effective_chat.id)


def main():
    if not TOKEN:
        raise ValueError("Falta la variable de entorno TOKEN")
    app = Application.builder().token(TOKEN).build()
    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CallbackQueryHandler(botones_callback))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, vigilar_mensajes))
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
