from decimal import Decimal
from io import BytesIO
from pathlib import Path
from urllib.request import Request, urlopen

from django.conf import settings
from django.core.files.base import ContentFile
from django.core.management.base import BaseCommand
from django.db import transaction
from PIL import Image

from store.models import (
    AvailabilityStatus,
    Category,
    Department,
    Product,
    ProductCondition,
    ProductImage,
)


PERIPHERALS_CATALOG = [
    # --- Teclados ---
    {
        "sku": "KBD-KEY-Q1PRO",
        "name": "Keychron Q1 Pro QMK/VIA",
        "category": "Teclados",
        "brand": "Keychron",
        "model_name": "Q1 Pro Wireless 75%",
        "price": Decimal("199.00"),
        "sale_price": Decimal("179.00"),
        "stock_quantity": 8,
        "featured": True,
        "warranty": "1 año de garantía oficial Keychron.",
        "description": "Teclado mecánico custom de aluminio CNC formato 75% con knob rotativo, Bluetooth 5.1, cable USB-C y soporte QMK/VIA.",
        "image_filename": "kbd-keychron-q1-pro.jpg",
        "image_url": "https://www.keychron.com/cdn/shop/products/Keychron-Q1-Pro-QMK-VIA-wireless-custom-mechanical-keyboard-knob-75_-layout-full-aluminum-black-frame-for-Mac-Windows-Linux-barebone.jpg",
        "specs": {
            "keyboard_type": "Mecánico",
            "form_factor": "75%",
            "layout": "Inglés",
            "connection": "Inalámbrico",
            "switch_type": "Keychron K Pro Red (Hot-Swappable)",
            "lighting": "RGB",
            "compatibility": "Windows, macOS, Linux",
        },
    },
    {
        "sku": "KBD-LOG-PROXTKL",
        "name": "Logitech G Pro X TKL Lightspeed",
        "category": "Teclados",
        "brand": "Logitech G",
        "model_name": "Pro X TKL Lightspeed",
        "price": Decimal("189.00"),
        "sale_price": None,
        "stock_quantity": 10,
        "featured": True,
        "warranty": "2 años de garantía Logitech.",
        "description": "Teclado tenkeyless diseñado para esports con tecnología inalámbrica Lightspeed de 1 ms y keycaps PBT.",
        "image_filename": "kbd-logitech-prox-tkl-v2.jpg",
        "image_url": "https://cdn.panacompu.com/cdn-img/pv/logitech-g-pro-x-tkl-lightspeed-white-front1-view.jpg?width=400&height=400&fixedwidthheight=true",
        "specs": {
            "keyboard_type": "Mecánico",
            "form_factor": "TKL",
            "layout": "Español",
            "connection": "Inalámbrico",
            "switch_type": "GX Brown Tactile",
            "lighting": "RGB",
            "compatibility": "Windows 10/11",
        },
    },
    # --- Mouses ---
    {
        "sku": "MSE-LOG-SL2",
        "name": "Logitech G Pro X Superlight 2",
        "category": "Mouses",
        "brand": "Logitech G",
        "model_name": "Pro X Superlight 2 White",
        "price": Decimal("159.00"),
        "sale_price": Decimal("145.00"),
        "stock_quantity": 12,
        "featured": True,
        "warranty": "2 años de garantía Logitech.",
        "description": "Mouse competitivo ultraligero de 60 g con sensor HERO 2 de hasta 32.000 DPI y switches híbridos Lightforce.",
        "image_filename": "mse-superlight-2-v2.jpg",
        "image_url": "https://sigmatiendas.com/cdn/shop/files/0669865_605030_grande.jpg?v=1748960147",
        "specs": {
            "sensor": "HERO 2 Óptico",
            "dpi": "32000",
            "weight_g": "60",
            "connection": "Inalámbrico",
            "switch_type": "Lightforce Híbrido Óptico-Mecánico",
            "button_count": "5",
            "shape": "Simétrico / Ambidiestro",
            "compatibility": "Windows, macOS",
        },
    },
    {
        "sku": "MSE-RAZ-DAV3PRO",
        "name": "Razer DeathAdder V3 Pro",
        "category": "Mouses",
        "brand": "Razer",
        "model_name": "DeathAdder V3 Pro Black",
        "price": Decimal("149.00"),
        "sale_price": None,
        "stock_quantity": 9,
        "featured": False,
        "warranty": "2 años de garantía Razer.",
        "description": "Mouse ergonómico inalámbrico de 63 g equipado con sensor óptico Focus Pro 30K y HyperSpeed Wireless.",
        "image_filename": "mse-deathadder-v3-pro.webp",
        "image_url": "https://assets2.razerzone.com/images/pnx.assets/0b563e8fa9265024d0ea3d4da61530f6/razer-deathadder-v3-pro-black-500x500-2.webp",
        "specs": {
            "sensor": "Razer Focus Pro 30K",
            "dpi": "30000",
            "weight_g": "63",
            "connection": "Inalámbrico",
            "switch_type": "Razer Optical Gen-3",
            "button_count": "5",
            "shape": "Ergonómico diestro",
            "compatibility": "Windows 10/11",
        },
    },
    # --- Audífonos ---
    {
        "sku": "HEAD-HX-CLOUD3WL",
        "name": "HyperX Cloud III Wireless",
        "category": "Audífonos",
        "brand": "HyperX",
        "model_name": "Cloud III Wireless",
        "price": Decimal("149.00"),
        "sale_price": Decimal("129.00"),
        "stock_quantity": 11,
        "featured": True,
        "warranty": "2 años de garantía HyperX.",
        "description": "Audífonos gaming inalámbricos con hasta 120 horas de batería, drivers de 53 mm y micrófono de 10 mm con cancelación.",
        "image_filename": "head-cloud-iii-wl.jpg",
        "image_url": "http://row.hyperx.com/cdn/shop/files/hyperx_cloud_iii_wireless_black_77z45aa_main_1.jpg?v=1793386422",
        "specs": {
            "headphone_type": "Over-ear",
            "connection": "Inalámbrico 2.4 GHz (USB-C / USB-A)",
            "microphone": True,
            "impedance_ohm": "64",
            "frequency_response": "10 Hz – 21 kHz",
            "sound": "DTS Headphone:X Spatial Audio",
            "compatibility": "PC, PS5, PS4, Nintendo Switch",
        },
    },
    {
        "sku": "HEAD-SS-NOVA7",
        "name": "SteelSeries Arctis Nova 7 Wireless",
        "category": "Audífonos",
        "brand": "SteelSeries",
        "model_name": "Arctis Nova 7",
        "price": Decimal("179.00"),
        "sale_price": None,
        "stock_quantity": 7,
        "featured": False,
        "warranty": "1 año de garantía SteelSeries.",
        "description": "Audio espacial 360° con doble conexión simultánea (2.4 GHz + Bluetooth) y micrófono retráctil ClearCast Gen 2.",
        "image_filename": "head-arctis-nova-7.webp",
        "image_url": "https://images.ctfassets.net/hmm5mo4qf4mf/7q4Albw6NUExRzIontNKJT/11deab43c96cd978e11cbf55fe9ca2cd/arctis_nova_7_wl_black_pdp_img_buy_1.png?fm=webp&q=90&fit=scale&w=1920",
        "specs": {
            "headphone_type": "Over-ear",
            "connection": "Dual 2.4 GHz Wireless + Bluetooth",
            "microphone": True,
            "impedance_ohm": "36",
            "frequency_response": "20 Hz – 22 kHz",
            "sound": "Tempest 3D / Sonar Spatial Audio",
            "compatibility": "PC, PS5, Mac, Switch, Móvil",
        },
    },
    # --- Monitores ---
    {
        "sku": "MON-LG-27GP850",
        "name": "LG UltraGear 27GP850-B 27\" QHD",
        "category": "Monitores",
        "brand": "LG",
        "model_name": "27GP850-B Nano IPS",
        "price": Decimal("329.00"),
        "sale_price": Decimal("295.00"),
        "stock_quantity": 6,
        "featured": True,
        "warranty": "2 años de garantía LG.",
        "description": "Monitor gaming Nano IPS de 27 pulgadas QHD (2560x1440) a 180 Hz (OC) con tiempo de respuesta de 1 ms GtG.",
        "image_filename": "mon-lg-27gp850.jpg",
        "image_url": "https://www.lg.com/cac/images/monitores/md07539241/gallery/D1.jpg",
        "specs": {
            "screen_size_in": "27",
            "resolution": "2560 × 1440",
            "panel_type": "IPS",
            "refresh_rate_hz": "180",
            "response_ms": "1",
            "adaptive_sync": "NVIDIA G-SYNC Compatible & AMD FreeSync Premium",
            "connectivity": "2x HDMI 2.0, 1x DisplayPort 1.4, Hub USB",
        },
    },
    {
        "sku": "MON-ASUS-VG249Q",
        "name": "ASUS TUF Gaming VG249Q 24\" FHD",
        "category": "Monitores",
        "brand": "ASUS",
        "model_name": "TUF VG249Q",
        "price": Decimal("189.00"),
        "sale_price": None,
        "stock_quantity": 9,
        "featured": False,
        "warranty": "3 años de garantía ASUS.",
        "description": "Monitor IPS Full HD de 23.8 pulgadas y 144 Hz con tecnología ELMB de 1 ms y base ergonómica completa.",
        "image_filename": "mon-asus-vg249q.png",
        "image_url": "https://www.asus.com/media/global/gallery/kinvgp9v9xzibpqd_setting_xxx_0_90_end_800.png",
        "specs": {
            "screen_size_in": "23.8",
            "resolution": "1920 × 1080",
            "panel_type": "IPS",
            "refresh_rate_hz": "144",
            "response_ms": "1",
            "adaptive_sync": "AMD FreeSync",
            "connectivity": "HDMI 1.4, DisplayPort 1.2, VGA",
        },
    },
    # --- Micrófonos ---
    {
        "sku": "MIC-HX-QUADCASTS",
        "name": "HyperX QuadCast S",
        "category": "Micrófonos",
        "brand": "HyperX",
        "model_name": "QuadCast S RGB",
        "price": Decimal("159.00"),
        "sale_price": Decimal("139.00"),
        "stock_quantity": 10,
        "featured": True,
        "warranty": "2 años de garantía HyperX.",
        "description": "Micrófono de condensador USB-C con iluminación RGB personalizable, montura antivibración y 4 patrones polares.",
        "image_filename": "mic-hyperx-quadcast-s.png",
        "image_url": "https://hp.widen.net/content/mnprk7ib7l/png/mnprk7ib7l.png?w=800&h=600&dpi=72&color=ffffff00",
        "specs": {
            "microphone_type": "Condensador",
            "connection": "USB-C a USB-A",
            "polar_pattern": "Estéreo, Omnidireccional, Cardioide, Bidireccional",
            "frequency_response": "20 Hz – 20 kHz",
            "sensitivity": "-36 dB (1V/Pa a 1 kHz)",
            "additional_features": "Sensor tap-to-mute, filtro antipop interno, soporte shock-mount",
        },
    },
    {
        "sku": "MIC-SHU-MV7",
        "name": "Shure MV7 Podcast USB/XLR",
        "category": "Micrófonos",
        "brand": "Shure",
        "model_name": "MV7 Dynamic",
        "price": Decimal("249.00"),
        "sale_price": None,
        "stock_quantity": 6,
        "featured": False,
        "warranty": "2 años de garantía Shure.",
        "description": "Micrófono dinámico híbrido USB y XLR inspirado en el SM7B, con aislamiento de voz ideal para streaming y podcast.",
        "image_filename": "mic-shure-mv7.webp",
        "image_url": "https://products.shureweb.eu/cdn-cgi/image/width=1380,height=1380,format=auto/shure_product_db/product_images/files/7e6/df3/c2-/original/572932f9ccc7c1db876361fff17aa5c0.webp",
        "specs": {
            "microphone_type": "Dinámico",
            "connection": "USB-C / Micro-USB y XLR",
            "polar_pattern": "Cardioide unidireccional",
            "frequency_response": "50 Hz – 16 kHz",
            "sensitivity": "-55 dBV/Pa (XLR) / -47 dBFS/Pa (USB)",
            "additional_features": "Panel táctil, monitorización 3.5mm sin latencia, App ShurePlus MOTIV",
        },
    },
    # --- Mousepads ---
    {
        "sku": "MPAD-LOG-G840",
        "name": "Logitech G840 XL",
        "category": "Mousepads",
        "brand": "Logitech G",
        "model_name": "G840 Extra Large",
        "price": Decimal("49.00"),
        "sale_price": Decimal("42.00"),
        "stock_quantity": 16,
        "featured": False,
        "warranty": "2 años de garantía Logitech.",
        "description": "Alfombrilla extendida para escritorio completo (900 x 400 mm) calibrada para sensores Logitech G.",
        "image_filename": "mpad-logitech-g840-v2.jpg",
        "image_url": "https://c1.neweggimages.com/productimage/nb640/BP4YS26082803J6XQ71.jpg",
        "specs": {
            "dimensions": "900 × 400 × 3 mm",
            "surface": "Tela optimizada para rendimiento",
            "base": "Goma antideslizante de alta adherencia",
        },
    },
    {
        "sku": "MPAD-SS-QCKHEAVYL",
        "name": "SteelSeries QcK Heavy Large",
        "category": "Mousepads",
        "brand": "SteelSeries",
        "model_name": "QcK Heavy L",
        "price": Decimal("34.00"),
        "sale_price": None,
        "stock_quantity": 20,
        "featured": False,
        "warranty": "1 año de garantía SteelSeries.",
        "description": "Mousepad extra grueso de 6 mm que amortigua imperfecciones de la mesa con tela microtejida de precisión.",
        "image_filename": "mpad-qck-heavy-l.webp",
        "image_url": "https://images.ctfassets.net/hmm5mo4qf4mf/j6vXqER5zd4F95ExjPgVw/4fec73913ad31e09dfec7daaf909b1d3/heavy-L-BLACK-buy1.png?fm=webp&q=90&fit=scale&w=1920",
        "specs": {
            "dimensions": "450 × 400 × 6 mm",
            "surface": "Tela exclusiva QcK microtejida",
            "base": "Goma gruesa de 6 mm antideslizante",
        },
    },
    # --- Controles y mandos ---
    {
        "sku": "CTRL-SONY-DS5",
        "name": "Sony DualSense Wireless PS5",
        "category": "Controles y mandos",
        "brand": "Sony",
        "model_name": "DualSense White",
        "price": Decimal("74.00"),
        "sale_price": Decimal("69.00"),
        "stock_quantity": 14,
        "featured": True,
        "warranty": "1 año de garantía oficial.",
        "description": "Mando inalámbrico con retroalimentación háptica inmersiva, gatillos adaptativos dinámicos y puerto USB-C.",
        "image_filename": "ctrl-dualsense-v2.jpg",
        "image_url": "https://c1.neweggimages.com/productimage/nb640/A468D2303171AE8SMDA.jpg",
        "specs": {
            "platform": "PlayStation 5, PC",
            "connection": "Bluetooth 5.1 y USB-C",
            "power_type": "Batería interna recargable (1560 mAh)",
            "compatibility": "PS5, Windows (Steam/USB), macOS, iOS, Android",
            "special_features": "Retroalimentación háptica, gatillos adaptativos, micrófono y altavoz integrados",
        },
    },
    {
        "sku": "CTRL-MS-XBOXBLK",
        "name": "Xbox Wireless Controller Carbon Black",
        "category": "Controles y mandos",
        "brand": "Microsoft",
        "model_name": "Carbon Black Gen9",
        "price": Decimal("64.00"),
        "sale_price": None,
        "stock_quantity": 15,
        "featured": False,
        "warranty": "1 año de garantía oficial.",
        "description": "Mando Xbox Series con agarre texturizado, cruceta híbrida de precisión y emparejamiento rápido Bluetooth.",
        "image_filename": "ctrl-xbox-black-v2.png",
        "image_url": "https://wallpapers.com/images/hd/black-xbox-wireless-controller-7f3ln9c1v7jj0oys.png",
        "specs": {
            "platform": "Xbox Series X|S, Xbox One, PC",
            "connection": "Xbox Wireless, Bluetooth, USB-C",
            "power_type": "2 pilas AA o kit batería recargable USB-C",
            "compatibility": "Xbox, Windows 10/11, Android, iOS",
            "special_features": "Cruceta híbrida, botón Compartir dedicado, conector headset 3.5 mm",
        },
    },
    # --- Accesorios ---
    {
        "sku": "ACC-ELG-SDMK2",
        "name": "Elgato Stream Deck MK.2",
        "category": "Accesorios",
        "brand": "Elgato",
        "model_name": "Stream Deck MK.2 Black",
        "price": Decimal("149.00"),
        "sale_price": Decimal("135.00"),
        "stock_quantity": 7,
        "featured": True,
        "warranty": "2 años de garantía Elgato.",
        "description": "Controlador de estudio con 15 teclas LCD personalizables para OBS, Twitch, Discord, audio y atajos de edición.",
        "image_filename": "acc-stream-deck-mk2.jpg",
        "image_url": "https://m.media-amazon.com/images/I/61gtdFnK+UL._AC_SL1500_.jpg",
        "specs": {
            "accessory_type": "Controlador de streaming y productividad (15 teclas LCD)",
            "connection": "USB-C a USB-A desmontable",
            "compatibility": "Windows 10/11, macOS 10.15+",
        },
    },
    {
        "sku": "ACC-LOG-C920E",
        "name": "Logitech C920s Pro HD Webcam",
        "category": "Accesorios",
        "brand": "Logitech",
        "model_name": "C920s Pro Full HD",
        "price": Decimal("74.00"),
        "sale_price": None,
        "stock_quantity": 12,
        "featured": False,
        "warranty": "2 años de garantía Logitech.",
        "description": "Cámara web Full HD 1080p a 30 fps con enfoque automático en vidrio HD y doble micrófono estéreo.",
        "image_filename": "acc-logitech-c920-v2.jpg",
        "image_url": "https://www.adorama.com/images/Large/LOGC920.jpg",
        "specs": {
            "accessory_type": "Webcam Full HD 1080p con enfoque automático",
            "connection": "USB-A Plug & Play (cable 1.5 m)",
            "compatibility": "Windows, macOS, ChromeOS, OBS, Zoom",
        },
    },
]


def _download_valid_image(url: str, dest_path: Path) -> bytes | None:
    if dest_path.exists() and dest_path.stat().st_size > 1024:
        return dest_path.read_bytes()
    req = Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 SenkaimonBot/1.0"
        },
    )
    with urlopen(req, timeout=20) as resp:
        raw = resp.read()
    img = Image.open(BytesIO(raw))
    img.verify()
    img_check = Image.open(BytesIO(raw))
    if img_check.format == "GIF" or img_check.width < 120 or img_check.height < 120:
        raise ValueError(f"Imagen inválida o muy pequeña ({img_check.format} {img_check.size})")
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    dest_path.write_bytes(raw)
    return raw


class Command(BaseCommand):
    help = "Descarga fotos reales y puebla 2 periféricos reales por categoría con specs técnicas completas."

    def handle(self, *args, **options):
        dept = Department.objects.filter(code=Department.PERIPHERALS).first()
        if not dept:
            self.stderr.write("No existe el departamento 'peripherals'.")
            return
        avail = AvailabilityStatus.objects.filter(code="available").first() or AvailabilityStatus.objects.first()
        cond = ProductCondition.objects.first()
        media_dir = Path(settings.MEDIA_ROOT) / "products"

        created_count = 0
        updated_count = 0
        for item in PERIPHERALS_CATALOG:
            cat = Category.objects.filter(department=dept, name__iexact=item["category"]).first()
            if not cat:
                self.stderr.write(f"Categoría '{item['category']}' no encontrada; saltando {item['sku']}.")
                continue

            dest_file = media_dir / item["image_filename"]
            img_bytes = None
            try:
                img_bytes = _download_valid_image(item["image_url"], dest_file)
            except Exception as exc:
                self.stderr.write(f"No se pudo descargar {item['image_url']}: {exc}")

            with transaction.atomic():
                product, created = Product.objects.update_or_create(
                    sku=item["sku"],
                    defaults={
                        "name": item["name"],
                        "department": dept,
                        "category": cat,
                        "brand": item["brand"],
                        "model_name": item["model_name"],
                        "price": item["price"],
                        "sale_price": item["sale_price"],
                        "availability_status": avail,
                        "condition_status": cond,
                        "inventory_mode": Product.InventoryMode.PHYSICAL,
                        "stock_quantity": item["stock_quantity"],
                        "stock_minimum": 2,
                        "featured": item["featured"],
                        "active": True,
                        "warranty": item["warranty"],
                        "description": item["description"],
                        "specs": item["specs"],
                    },
                )
                if img_bytes:
                    product.image.save(item["image_filename"], ContentFile(img_bytes), save=True)
                    product.images.all().delete()
                    pi = ProductImage(
                        product=product,
                        alt_text=item["name"],
                        position=1,
                        is_primary=True,
                    )
                    pi.image.save(item["image_filename"], ContentFile(img_bytes), save=True)
                if created:
                    created_count += 1
                else:
                    updated_count += 1

        self.stdout.write(
            self.style.SUCCESS(
                f"Periféricos reales listos: {created_count} creados, {updated_count} actualizados."
            )
        )
