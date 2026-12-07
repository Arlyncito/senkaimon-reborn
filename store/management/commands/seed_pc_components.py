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


COMPONENTS_CATALOG = [
    # --- Procesadores ---
    {
        "sku": "CPU-AMD-7600X",
        "name": "AMD Ryzen 5 7600X",
        "category": "Procesadores",
        "brand": "AMD",
        "model_name": "Ryzen 5 7600X",
        "price": Decimal("229.00"),
        "sale_price": Decimal("199.00"),
        "stock_quantity": 12,
        "featured": True,
        "warranty": "3 años de garantía oficial AMD.",
        "description": "Procesador de 6 núcleos y 12 hilos arquitectura Zen 4 para gaming de alta frecuencia en socket AM5.",
        "image_filename": "cpu-ryzen-7600x-box.png",
        "image_url": "https://cdn11.bigcommerce.com/s-7g81zn9sor/images/stencil/original/products/139/428/1890565-Ryzen-5-7000-series__75989.1676573298.png",
        "specs": {
            "family_generation": "Ryzen 7000 (Zen 4)",
            "socket": "AM5",
            "cores": "6",
            "threads": "12",
            "base_frequency": "4.7",
            "max_frequency": "5.3",
            "cache": "38 MB (L2+L3)",
            "tdp": "105",
            "integrated_graphics": True,
            "memory_type": "DDR5",
            "pcie": "PCIe 5.0 (24 líneas)",
            "cooler_included": False,
        },
    },
    {
        "sku": "CPU-AMD-7800X3D",
        "name": "AMD Ryzen 7 7800X3D",
        "category": "Procesadores",
        "brand": "AMD",
        "model_name": "Ryzen 7 7800X3D",
        "price": Decimal("419.00"),
        "sale_price": None,
        "stock_quantity": 7,
        "featured": True,
        "warranty": "3 años de garantía oficial AMD.",
        "description": "Procesador gaming con tecnología 3D V-Cache de 96 MB L3 para máximo rendimiento en FPS.",
        "image_filename": "cpu-ryzen-7800x3d-box.png",
        "image_url": "https://c1.neweggimages.com/productimage/nb640/19-113-793-03.png",
        "specs": {
            "family_generation": "Ryzen 7000X3D (Zen 4)",
            "socket": "AM5",
            "cores": "8",
            "threads": "16",
            "base_frequency": "4.2",
            "max_frequency": "5.0",
            "cache": "104 MB (96 MB L3)",
            "tdp": "120",
            "integrated_graphics": True,
            "memory_type": "DDR5",
            "pcie": "PCIe 5.0",
            "cooler_included": False,
        },
    },
    {
        "sku": "CPU-INT-14600K",
        "name": "Intel Core i5-14600K",
        "category": "Procesadores",
        "brand": "Intel",
        "model_name": "Core i5-14600K",
        "price": Decimal("299.00"),
        "sale_price": Decimal("279.00"),
        "stock_quantity": 9,
        "featured": False,
        "warranty": "3 años de garantía oficial Intel.",
        "description": "Procesador híbrido de 14 núcleos (6P + 8E) y 20 hilos ideal para gaming y productividad.",
        "image_filename": "cpu-intel-14600k-box.webp",
        "image_url": "https://http2.mlstatic.com/D_NQ_NP_994244-MLV72828253915_112023-O.webp",
        "specs": {
            "family_generation": "Intel Core 14ª Gen",
            "socket": "LGA1700",
            "cores": "14",
            "threads": "20",
            "base_frequency": "3.5",
            "max_frequency": "5.3",
            "cache": "24 MB Smart Cache",
            "tdp": "125",
            "integrated_graphics": True,
            "memory_type": "DDR5",
            "pcie": "PCIe 5.0 / 4.0",
            "cooler_included": False,
        },
    },
    # --- Tarjetas gráficas ---
    {
        "sku": "GPU-NV-4060",
        "name": "NVIDIA GeForce RTX 4060 8GB",
        "category": "Tarjetas gráficas",
        "brand": "NVIDIA",
        "model_name": "RTX 4060 8GB",
        "price": Decimal("329.00"),
        "sale_price": Decimal("299.00"),
        "stock_quantity": 10,
        "featured": True,
        "warranty": "2 años de garantía directa.",
        "description": "Gráfica Ada Lovelace con DLSS 3 y Ray Tracing eficiente para gaming 1080p Ultra.",
        "image_filename": "gpu-rtx-4060-model.png",
        "image_url": "https://www.inno3d.com/sites/default/files/2024-05/LP_4060_COMPACT_banner_1920x1322.png",
        "specs": {
            "graphics_chip": "AD107 (Ada Lovelace)",
            "vram_gb": "8",
            "memory_type": "GDDR6",
            "interface": "PCIe 4.0 x8",
            "frequency_mhz": "2460",
            "power_w": "115",
            "power_connectors": "1x 8-pin",
            "length_mm": "240",
            "fan_count": "2",
            "resolutions_features": "1080p/1440p, DLSS 3, Frame Gen, Ray Tracing",
        },
    },
    {
        "sku": "GPU-NV-4070S",
        "name": "NVIDIA GeForce RTX 4070 Super 12GB",
        "category": "Tarjetas gráficas",
        "brand": "NVIDIA",
        "model_name": "RTX 4070 Super",
        "price": Decimal("629.00"),
        "sale_price": None,
        "stock_quantity": 5,
        "featured": True,
        "warranty": "2 años de garantía directa.",
        "description": "Rendimiento superior en 1440p y 4K con 12 GB GDDR6X y DLSS 3.5.",
        "image_filename": "gpu-rtx-4070s-model.jpg",
        "image_url": "https://www.nvidia.com/content/dam/en-zz/Solutions/geforce/graphic-cards/40-series/rtx-4070-4070ti/geforce-rtx-4070-super-og-1200x630.jpg",
        "specs": {
            "graphics_chip": "AD104 (Ada Lovelace)",
            "vram_gb": "12",
            "memory_type": "GDDR6X",
            "interface": "PCIe 4.0 x16",
            "frequency_mhz": "2475",
            "power_w": "220",
            "power_connectors": "1x 16-pin (12VHPWR)",
            "length_mm": "267",
            "fan_count": "3",
            "resolutions_features": "1440p/4K, DLSS 3.5, AV1 Encode",
        },
    },
    {
        "sku": "GPU-AMD-7800XT",
        "name": "AMD Radeon RX 7800 XT 16GB",
        "category": "Tarjetas gráficas",
        "brand": "AMD",
        "model_name": "RX 7800 XT",
        "price": Decimal("519.00"),
        "sale_price": Decimal("489.00"),
        "stock_quantity": 6,
        "featured": False,
        "warranty": "2 años de garantía directa.",
        "description": "16 GB GDDR6 con bus de 256 bits para rasterizado extremo en 1440p.",
        "image_filename": "gpu-rx-7800xt-model.webp",
        "image_url": "https://dropreference.com/assets/images/components/gpu/7800_xt.webp",
        "specs": {
            "graphics_chip": "Navi 32 (RDNA 3)",
            "vram_gb": "16",
            "memory_type": "GDDR6",
            "interface": "PCIe 4.0 x16",
            "frequency_mhz": "2430",
            "power_w": "263",
            "power_connectors": "2x 8-pin",
            "length_mm": "280",
            "fan_count": "3",
            "resolutions_features": "1440p/4K, FSR 3, DisplayPort 2.1",
        },
    },
    # --- Memorias RAM ---
    {
        "sku": "RAM-COR-32G6000",
        "name": "Corsair Vengeance 32GB (2x16GB) DDR5 6000MHz",
        "category": "Memorias RAM",
        "brand": "Corsair",
        "model_name": "Vengeance DDR5 6000",
        "price": Decimal("119.00"),
        "sale_price": Decimal("105.00"),
        "stock_quantity": 18,
        "featured": True,
        "warranty": "Garantía limitada de por vida Corsair.",
        "description": "Kit Dual Channel 32 GB optimizado para AMD EXPO e Intel XMP 3.0.",
        "image_filename": "ram-ddr5-corsair-model.webp",
        "image_url": "https://assets.corsair.com/image/upload/c_pad,q_auto,h_1024,w_1024,f_auto/products/Memory/vengeance-ddr5-blk-config/Gallery/Vengeance-DDR5-2UP-16GB-BLACK_01.webp",
        "specs": {
            "capacity_gb": "32",
            "ddr_type": "DDR5",
            "frequency_mhz": "6000",
            "latency": "CL30-36-36-76",
            "module_count": "2",
            "form_factor": "DIMM",
            "voltage_v": "1.35",
            "compatibility": "AMD EXPO / Intel XMP 3.0",
        },
    },
    {
        "sku": "RAM-KIN-16G5600",
        "name": "Kingston Fury Beast 16GB (2x8GB) DDR5 5600MHz",
        "category": "Memorias RAM",
        "brand": "Kingston",
        "model_name": "Fury Beast DDR5",
        "price": Decimal("69.00"),
        "sale_price": None,
        "stock_quantity": 20,
        "featured": False,
        "warranty": "Garantía de por vida Kingston.",
        "description": "Memoria DDR5 de bajo perfil con disipador negro para equipos compactos.",
        "image_filename": "ram-ddr5-kingston-model.jpg",
        "image_url": "https://media.kingston.com/kingston/product/FURY_Beast_Black_RGB_DDR5_1-sm.jpg",
        "specs": {
            "capacity_gb": "16",
            "ddr_type": "DDR5",
            "frequency_mhz": "5600",
            "latency": "CL36-38-38",
            "module_count": "2",
            "form_factor": "DIMM",
            "voltage_v": "1.25",
            "compatibility": "Intel XMP 3.0 / AMD EXPO",
        },
    },
    # --- Placas madre ---
    {
        "sku": "MB-MSI-B650TOM",
        "name": "MSI MAG B650 Tomahawk WiFi",
        "category": "Placas madre",
        "brand": "MSI",
        "model_name": "MAG B650 Tomahawk WiFi",
        "price": Decimal("219.00"),
        "sale_price": Decimal("199.00"),
        "stock_quantity": 8,
        "featured": True,
        "warranty": "3 años de garantía MSI.",
        "description": "Placa madre ATX robusta para Ryzen 7000/8000/9000 con VRM de 14+2+1 fases y Wi-Fi 6E.",
        "image_filename": "mb-b650-tomahawk-model.png",
        "image_url": "https://storage-asset.msi.com/global/picture/image/feature/mb/B650/MAG-B650-TOMAHAWK-WIFI/mag-b650-tomahawk-wifi.png",
        "specs": {
            "socket": "AM5",
            "chipset": "AMD B650",
            "form_factor": "ATX",
            "memory_type": "DDR5",
            "ram_slots": "4",
            "max_ram_gb": "192",
            "m2_slots": "3",
            "sata_ports": "6",
            "pcie_slots": "2x PCIe x16, 1x PCIe x1",
            "connectivity": "2.5G LAN, USB-C 20Gbps, Audio 7.1",
            "wifi": True,
            "bluetooth": True,
            "power_connectors": "24-pin ATX + 2x 8-pin EPS",
        },
    },
    {
        "sku": "MB-ASUS-B760TUF",
        "name": "ASUS TUF Gaming B760-Plus WiFi",
        "category": "Placas madre",
        "brand": "ASUS",
        "model_name": "TUF B760-Plus WiFi",
        "price": Decimal("209.00"),
        "sale_price": None,
        "stock_quantity": 6,
        "featured": False,
        "warranty": "3 años de garantía ASUS.",
        "description": "Placa madre ATX LGA1700 de grado militar compatible con Intel Core 12ª, 13ª y 14ª Gen.",
        "image_filename": "mb-b760-tuf-model.png",
        "image_url": "https://dlcdnwebimgs.asus.com/gain/0d3ac05a-d10b-4d8e-8fc8-90f990cca7d7/",
        "specs": {
            "socket": "LGA1700",
            "chipset": "Intel B760",
            "form_factor": "ATX",
            "memory_type": "DDR5",
            "ram_slots": "4",
            "max_ram_gb": "192",
            "m2_slots": "3",
            "sata_ports": "4",
            "pcie_slots": "1x PCIe 5.0 x16, 1x PCIe 4.0 x16",
            "connectivity": "2.5G LAN, Wi-Fi 6, USB-C 20Gbps",
            "wifi": True,
            "bluetooth": True,
            "power_connectors": "24-pin ATX + 8+4-pin EPS",
        },
    },
    # --- Almacenamiento ---
    {
        "sku": "SSD-SAM-990PRO1T",
        "name": "Samsung 990 PRO 1TB NVMe M.2",
        "category": "SSD NVMe",
        "brand": "Samsung",
        "model_name": "990 PRO 1TB",
        "price": Decimal("109.00"),
        "sale_price": Decimal("94.00"),
        "stock_quantity": 15,
        "featured": True,
        "warranty": "5 años de garantía Samsung.",
        "description": "SSD PCIe 4.0 de altísima velocidad secuencial para gaming y edición profesional.",
        "image_filename": "ssd-990-pro-model.jpg",
        "image_url": "https://c1.neweggimages.com/productimage/nb640/20-147-860-01.jpg",
        "specs": {
            "capacity_gb": "1000",
            "drive_type": "SSD",
            "technology": "NVMe",
            "interface": "PCIe 4.0 x4",
            "form_factor": "M.2 2280",
            "read_speed_mbps": "7450",
            "write_speed_mbps": "6900",
            "tbw": "600",
        },
    },
    {
        "sku": "SSD-WD-SN850X2T",
        "name": "WD Black SN850X 2TB NVMe M.2",
        "category": "SSD NVMe",
        "brand": "Western Digital",
        "model_name": "SN850X 2TB",
        "price": Decimal("169.00"),
        "sale_price": None,
        "stock_quantity": 11,
        "featured": False,
        "warranty": "5 años de garantía Western Digital.",
        "description": "Almacenamiento NVMe Gen4 de 2 TB con Game Mode 2.0 para tiempos de carga mínimos.",
        "image_filename": "ssd-sn850x-box.png",
        "image_url": "https://www.sandisk.com/content/dam/sandisk/en-us/assets/products/internal-storage/wd-black-sn850x-nvme-ssd/gallery/wd-black-sn850x-nvme-ssd-front.png",
        "specs": {
            "capacity_gb": "2000",
            "drive_type": "SSD",
            "technology": "NVMe",
            "interface": "PCIe 4.0 x4",
            "form_factor": "M.2 2280",
            "read_speed_mbps": "7300",
            "write_speed_mbps": "6600",
            "tbw": "1200",
        },
    },
    # --- Fuentes de poder ---
    {
        "sku": "PSU-COR-RM750E",
        "name": "Corsair RM750e 750W 80+ Gold",
        "category": "Fuentes de poder",
        "brand": "Corsair",
        "model_name": "RM750e ATX 3.0",
        "price": Decimal("109.00"),
        "sale_price": Decimal("99.00"),
        "stock_quantity": 10,
        "featured": True,
        "warranty": "7 años de garantía Corsair.",
        "description": "Fuente totalmente modular ATX 3.0 con conector PCIe 5.0 12VHPWR incluido.",
        "image_filename": "psu-rm750e.webp",
        "image_url": "https://assets.corsair.com/image/upload/c_pad,q_85,h_1920,w_1920,f_auto/v1680721027/products/Power-Supply-Units/base-rme-series-psu-config/CP-9020248/Gallery/RM750e_01.webp",
        "specs": {
            "power_w": "750",
            "certification": "80 Plus Gold",
            "modularity": "Full Modular",
            "form_factor": "ATX 3.0",
            "connectors": "1x 24-pin, 2x EPS 8-pin, 1x 12VHPWR, 3x PCIe 8-pin",
            "length_mm": "140",
            "protections": "OVP, UVP, SCP, OTP, OPP",
        },
    },
    {
        "sku": "PSU-SEA-GX850",
        "name": "Seasonic Focus GX-850 850W 80+ Gold",
        "category": "Fuentes de poder",
        "brand": "Seasonic",
        "model_name": "Focus GX-850",
        "price": Decimal("139.00"),
        "sale_price": None,
        "stock_quantity": 8,
        "featured": False,
        "warranty": "10 años de garantía Seasonic.",
        "description": "Fuente de 850W silenciosa con condensadores japoneses 105°C y modo híbrido de ventilador.",
        "image_filename": "psu-gx850.webp",
        "image_url": "https://seasonic.com/wp-content/uploads/2024/02/FOCUS-GX-white-back-panel-angled-t-scaled.webp",
        "specs": {
            "power_w": "850",
            "certification": "80 Plus Gold",
            "modularity": "Full Modular",
            "form_factor": "ATX 3.0",
            "connectors": "1x 24-pin, 2x EPS 8-pin, 1x 12VHPWR, 4x PCIe 8-pin",
            "length_mm": "140",
            "protections": "OPP, OVP, UVP, OCP, OTP, SCP",
        },
    },
    # --- Gabinetes ---
    {
        "sku": "CASE-COR-4000D",
        "name": "Corsair 4000D Airflow",
        "category": "Gabinetes",
        "brand": "Corsair",
        "model_name": "4000D Airflow Negro",
        "price": Decimal("104.00"),
        "sale_price": Decimal("89.00"),
        "stock_quantity": 9,
        "featured": True,
        "warranty": "2 años de garantía Corsair.",
        "description": "Gabinete Mid-Tower ATX de alto flujo de aire con panel frontal perforado y gestión de cables RapidRoute.",
        "image_filename": "case-4000d-airflow.webp",
        "image_url": "https://assets.corsair.com/image/upload/c_pad,q_85,h_1920,w_1920,f_auto/products/Cases/base-4000d-airflow-config/Gallery/4000D_AF_BLACK_01.webp",
        "specs": {
            "form_factor": "ATX",
            "motherboard_compatibility": "ATX, Micro-ATX, Mini-ITX",
            "dimensions": "453 x 230 x 466 mm",
            "gpu_max_length_mm": "360",
            "cooler_max_height_mm": "170",
            "radiator_compatibility": "360mm frontal, 280mm superior",
            "included_fans": "2",
            "front_ports": "1x USB 3.2 Gen 2 Type-C, 1x USB 3.0, Audio/Mic",
        },
    },
    {
        "sku": "CASE-NZXT-H5FLOW",
        "name": "NZXT H5 Flow",
        "category": "Gabinetes",
        "brand": "NZXT",
        "model_name": "H5 Flow Compact ATX",
        "price": Decimal("94.00"),
        "sale_price": None,
        "stock_quantity": 7,
        "featured": False,
        "warranty": "2 años de garantía NZXT.",
        "description": "Gabinete ATX compacto con ventilador inferior dedicado inclinado hacia la tarjeta gráfica.",
        "image_filename": "case-nzxt-h5flow.webp",
        "image_url": "https://nzxt.com/images/width=2000,format=auto/0c35fd267a94f8e7771197df562afd7287bd04cce4a2ae487697b50dfed23a51",
        "specs": {
            "form_factor": "ATX",
            "motherboard_compatibility": "ATX, Micro-ATX, Mini-ITX",
            "dimensions": "464 x 227 x 446 mm",
            "gpu_max_length_mm": "365",
            "cooler_max_height_mm": "165",
            "radiator_compatibility": "280mm frontal, 240mm superior",
            "included_fans": "2",
            "front_ports": "1x USB 3.2 Gen 2 Type-C, 1x USB 3.2 Gen 1 Type-A, Audio",
        },
    },
    # --- Refrigeración y coolers ---
    {
        "sku": "COOL-COR-H100I",
        "name": "Corsair iCUE H100i RGB Elite 240mm",
        "category": "Refrigeración y coolers",
        "brand": "Corsair",
        "model_name": "iCUE H100i RGB 240mm",
        "price": Decimal("139.00"),
        "sale_price": Decimal("124.00"),
        "stock_quantity": 8,
        "featured": True,
        "warranty": "5 años de garantía Corsair.",
        "description": "Refrigeración líquida AIO de 240 mm con dos ventiladores AF120 RGB Elite y placa fría de cobre.",
        "image_filename": "cooler-h100i-rgb.webp",
        "image_url": "https://assets.corsair.com/image/upload/c_pad,q_85,h_1920,w_1920,f_auto/products/Liquid-Cooling/CW-9061001-WW/iCUE_LINK_H100i_RGB_01.webp",
        "specs": {
            "cooling_type": "Líquida AIO",
            "socket_compatibility": "AM5, AM4, LGA1700, LGA1851",
            "radiator_size_mm": "240",
            "dimensions": "277 x 120 x 27 mm",
            "fan_count": "2",
            "fan_speed_rpm": "1850",
            "noise_db": "28",
            "connection": "4-pin PWM + USB-C iCUE",
        },
    },
    {
        "sku": "COOL-DC-AK620",
        "name": "DeepCool AK620",
        "category": "Refrigeración y coolers",
        "brand": "DeepCool",
        "model_name": "AK620 Dual Tower",
        "price": Decimal("64.00"),
        "sale_price": None,
        "stock_quantity": 12,
        "featured": False,
        "warranty": "3 años de garantía DeepCool.",
        "description": "Disipador por aire de doble torre y 6 heatpipes de cobre con capacidad térmica hasta 260W TDP.",
        "image_filename": "cooler-ak620-air.jpg",
        "image_url": "https://cdn.deepcool.com/public/ProductFile/DEEPCOOL/Cooling/CPUAirCoolers/AK620/Gallery/800X800/02.jpg?auto=format,compress&q=90",
        "specs": {
            "cooling_type": "Aire",
            "socket_compatibility": "AM5, AM4, LGA1700, LGA1200",
            "radiator_size_mm": "0",
            "dimensions": "129 x 138 x 160 mm",
            "fan_count": "2",
            "fan_speed_rpm": "1850",
            "noise_db": "28",
            "connection": "4-pin PWM",
        },
    },
    # --- Ventiladores ---
    {
        "sku": "FAN-NOC-A12X25",
        "name": "Noctua NF-A12x25 PWM 120mm",
        "category": "Ventiladores",
        "brand": "Noctua",
        "model_name": "NF-A12x25 PWM",
        "price": Decimal("32.00"),
        "sale_price": None,
        "stock_quantity": 16,
        "featured": False,
        "warranty": "6 años de garantía Noctua.",
        "description": "Ventilador de 120 mm de altísima presión estática y operación ultrasilenciosa con rodamiento SSO2.",
        "image_filename": "fan-noctua-a12x25.jpg",
        "image_url": "https://cdn.noctua.at/media/nf_a12x25_1.jpg",
        "specs": {
            "fan_size_mm": "120",
            "fan_speed_rpm": "2000",
            "noise_db": "22.6",
            "connection": "4-pin PWM",
            "lighting": "Sin iluminación",
        },
    },
    {
        "sku": "FAN-COR-AF120RGB",
        "name": "Corsair iCUE AF120 RGB Elite 120mm",
        "category": "Ventiladores",
        "brand": "Corsair",
        "model_name": "AF120 RGB Elite",
        "price": Decimal("34.00"),
        "sale_price": Decimal("29.00"),
        "stock_quantity": 18,
        "featured": False,
        "warranty": "2 años de garantía Corsair.",
        "description": "Ventilador PWM de 120 mm con tecnología AirGuide anti-vórtice y 8 LEDs ARGB direccionables.",
        "image_filename": "fan-corsair-af120.webp",
        "image_url": "https://assets.corsair.com/image/upload/c_pad,q_85,h_1920,w_1920,f_auto/products/Fans/CO-9050153-WW/CO-9050153-WWiCUE-AF120-RGB-ELITE-120mm-PWM-Fan-0.webp",
        "specs": {
            "fan_size_mm": "120",
            "fan_speed_rpm": "2100",
            "noise_db": "34",
            "connection": "4-pin PWM + ARGB",
            "lighting": "ARGB",
        },
    },
    # --- Accesorios / Otros componentes ---
    {
        "sku": "ACC-PC-KRYONAUT",
        "name": "Pasta térmica Thermal Grizzly Kryonaut 1g",
        "category": "Otros componentes",
        "brand": "Thermal Grizzly",
        "model_name": "Kryonaut 1g",
        "price": Decimal("11.00"),
        "sale_price": None,
        "stock_quantity": 25,
        "featured": False,
        "warranty": "Garantía de sellado original.",
        "description": "Compuesto térmico de alto rendimiento (12.5 W/m·K) para procesadores y tarjetas gráficas sin conductividad eléctrica.",
        "image_filename": "acc-kryonaut.jpg",
        "image_url": "https://store-cdn.cablemod.com/wp-content/uploads/2023/05/TG-K-015_R_FRONT-scaled-1080x1080.jpg",
        "specs": {
            "compatibility": "Universal CPU / GPU (AM5, LGA1700, etc.)",
            "interface": "Aplicación térmica directa (jeringa 1g)",
        },
    },
    {
        "sku": "ACC-PC-CABLE24",
        "name": "Kit Extensiones CableMod Pro ModMesh",
        "category": "Otros componentes",
        "brand": "CableMod",
        "model_name": "Pro ModMesh ATX",
        "price": Decimal("49.00"),
        "sale_price": None,
        "stock_quantity": 10,
        "featured": False,
        "warranty": "2 años de garantía CableMod.",
        "description": "Juego de cables extensores mallados premium con peines integrados (ATX 24-pin, EPS 8-pin y PCIe 8-pin).",
        "image_filename": "acc-cablemod-pro.jpg",
        "image_url": "https://www.cyberpuerta.mx/img/product/S/CP-CABLEMOD-CM-CAB-BKIT-N62KR-R-1.jpg",
        "specs": {
            "compatibility": "Universal para fuentes ATX modulares y no modulares",
            "interface": "ATX 24-pin + EPS + PCIe 8-pin",
        },
    },
]


def _download_valid_image(url: str, dest_path: Path) -> bytes | None:
    if dest_path.exists() and dest_path.stat().st_size > 1024:
        return dest_path.read_bytes()
    req = Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) SenkaimonBot/1.0"
        },
    )
    with urlopen(req, timeout=20) as resp:
        raw = resp.read()
    img = Image.open(BytesIO(raw))
    img.verify()
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    dest_path.write_bytes(raw)
    return raw


class Command(BaseCommand):
    help = "Descarga fotos reales y puebla componentes de PC con specs técnicas completas para el comparador."

    def handle(self, *args, **options):
        dept = Department.objects.filter(code=Department.COMPONENTS).first()
        if not dept:
            self.stderr.write("No existe el departamento 'components'.")
            return
        avail = AvailabilityStatus.objects.filter(code="available").first() or AvailabilityStatus.objects.first()
        cond = ProductCondition.objects.first()
        media_dir = Path(settings.MEDIA_ROOT) / "products"

        created_count = 0
        updated_count = 0
        for item in COMPONENTS_CATALOG:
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
                f"Componentes reales listos: {created_count} creados, {updated_count} actualizados."
            )
        )
