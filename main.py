import os
import logging
import sys
import httpx
import google.generativeai as genai
from fastapi import FastAPI, Request
import uvicorn
from dotenv import load_dotenv

# Load environment variables
load_dotenv()

# Setup logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    stream=sys.stdout
)
logger = logging.getLogger("automation_app")

# Configuration
WAHA_URL = os.environ.get("WAHA_URL", "").rstrip("/")
WAHA_API_KEY = os.environ.get("WAHA_API_KEY")
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY")

# Initialize Gemini
if GEMINI_API_KEY:
    genai.configure(api_key=GEMINI_API_KEY)
    gemini_model = genai.GenerativeModel('gemini-1.5-flash')
    logger.info("Gemini AI initialized.")
else:
    logger.warning("GEMINI_API_KEY not found. AI features will be disabled.")

app = FastAPI(title="WhatsApp Automation App")

@app.get("/")
def read_root():
    return {"status": "running", "waha_url": WAHA_URL, "gemini_enabled": GEMINI_API_KEY is not None}

@app.post("/webhook")
async def handle_webhook(request: Request):
    try:
        data = await request.json()
        event = data.get("event")
        payload = data.get("payload", {})
        
        if event in ["message", "message.any"]:
            message_body = payload.get("body", "")
            from_phone = payload.get("from", "")
            has_media = payload.get("hasMedia", False)
            
            logger.info(f"Pesan dari {from_phone}: {message_body} (Media: {has_media})")

            # FILTER: Deteksi Laporan Masalah Lapangan
            keywords = ["masalah", "laporan", "rusak", "bocor", "mati", "meter"]
            is_report = any(word in message_body.lower() for word in keywords) or has_media

            if is_report:
                logger.info(">>> MENDETEKSI LAPORAN MASALAH LAPANGAN <<<")
                
                report_summary = "Laporan Teks: " + message_body
                
                # Jika ada media (foto), kita analisis menggunakan Gemini
                if has_media and GEMINI_API_KEY:
                    media_data = await download_media(payload)
                    if media_data:
                        report_summary = await analyze_with_gemini(media_data, message_body)
                
                logger.info(f"HASIL ANALISIS: {report_summary}")
                
                # Kirim konfirmasi balik ke WhatsApp
                confirmation = f"Sistem: Laporan Anda telah diterima.\n\n*Ringkasan Laporan:*\n{report_summary}"
                await send_whatsapp_message(from_phone, confirmation)

        return {"status": "success"}
    except Exception as e:
        logger.error(f"Error processing webhook: {e}")
        return {"status": "error", "message": str(e)}

async def download_media(payload):
    """Mendownload media dari WAHA"""
    filename = payload.get("filename")
    if not filename:
        return None
        
    url = f"{WAHA_URL}/api/files/{filename}"
    headers = {"Authorization": f"Bearer {WAHA_API_KEY}"} if WAHA_API_KEY else {}
    
    async with httpx.AsyncClient() as client:
        try:
            response = await client.get(url, headers=headers)
            if response.status_code == 200:
                return response.content
            logger.error(f"Failed to download media: {response.status_code}")
        except Exception as e:
            logger.error(f"Download media error: {e}")
    return None

async def analyze_with_gemini(image_bytes, caption):
    """Menganalisis foto masalah meteran menggunakan Gemini AI"""
    try:
        prompt = f"Anda adalah asisten teknis PDAM. Analisis foto meteran air ini dan teks laporan berikut: '{caption}'. Identifikasi masalahnya (bocor, kaca pecah, angka tidak terbaca, dll) dan berikan ringkasan singkat dalam Bahasa Indonesia."
        
        # Prepare image for Gemini
        image_parts = [{"mime_type": "image/jpeg", "data": image_bytes}]
        
        response = gemini_model.generate_content([prompt, image_parts[0]])
        return response.text
    except Exception as e:
        logger.error(f"Gemini analysis error: {e}")
        return f"Gagal menganalisis foto: {str(e)}"

async def send_whatsapp_message(chat_id: str, text: str):
    """Kirim pesan via WAHA"""
    url = f"{WAHA_URL}/api/sendText"
    headers = {"Authorization": f"Bearer {WAHA_API_KEY}"} if WAHA_API_KEY else {}
    payload = {
        "chatId": chat_id,
        "text": text,
        "session": "default"
    }
    async with httpx.AsyncClient() as client:
        try:
            response = await client.post(url, json=payload, headers=headers)
            return response.json()
        except Exception as e:
            logger.error(f"Send message error: {e}")
            return None

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 8000))
    uvicorn.run(app, host="0.0.0.0", port=port)
