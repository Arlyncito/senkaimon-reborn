from django.db import migrations


SPECIFICATIONS = {
    ("components", "Procesadores"): [
        ("family_generation", "Familia y generación", "text", True, []),
        ("socket", "Socket", "choice", True, ["AM4", "AM5", "LGA1700", "LGA1851", "Otro"]),
        ("cores", "Núcleos", "number", True, []),
        ("threads", "Hilos", "number", True, []),
        ("base_frequency", "Frecuencia base (GHz)", "number", True, []),
        ("max_frequency", "Frecuencia máxima (GHz)", "number", True, []),
        ("cache", "Memoria caché", "text", False, []),
        ("tdp", "TDP (W)", "number", True, []),
        ("integrated_graphics", "Gráficos integrados", "boolean", True, []),
        ("memory_type", "Tipo de memoria compatible", "choice", True, ["DDR4", "DDR5", "Otro"]),
        ("pcie", "PCI Express compatible", "text", False, []),
        ("cooler_included", "Cooler incluido", "boolean", False, []),
    ],
    ("components", "Tarjetas gráficas"): [
        ("graphics_chip", "Chip gráfico", "text", True, []),
        ("vram_gb", "Memoria VRAM (GB)", "number", True, []),
        ("memory_type", "Tipo de memoria", "choice", True, ["GDDR6", "GDDR6X", "GDDR7", "Otro"]),
        ("interface", "Interfaz", "text", True, []),
        ("frequency_mhz", "Frecuencia (MHz)", "number", False, []),
        ("power_w", "Consumo energético (W)", "number", True, []),
        ("power_connectors", "Conectores de alimentación", "text", False, []),
        ("length_mm", "Longitud (mm)", "number", False, []),
        ("fan_count", "Número de ventiladores", "number", False, []),
        ("resolutions_features", "Resoluciones o características destacadas", "text", False, []),
    ],
    ("components", "Placas madre"): [
        ("socket", "Socket", "choice", True, ["AM4", "AM5", "LGA1700", "LGA1851", "Otro"]),
        ("chipset", "Chipset", "text", True, []),
        ("form_factor", "Formato", "choice", True, ["ATX", "Micro-ATX", "Mini-ITX", "E-ATX", "Otro"]),
        ("memory_type", "Tipo de memoria", "choice", True, ["DDR4", "DDR5", "Otro"]),
        ("ram_slots", "Ranuras RAM", "number", False, []),
        ("max_ram_gb", "Capacidad máxima de RAM (GB)", "number", False, []),
        ("m2_slots", "Ranuras M.2", "number", False, []),
        ("sata_ports", "Puertos SATA", "number", False, []),
        ("pcie_slots", "Ranuras PCIe", "text", False, []),
        ("connectivity", "Conectividad", "text", False, []),
        ("wifi", "Wi-Fi", "boolean", True, []),
        ("bluetooth", "Bluetooth", "boolean", True, []),
        ("power_connectors", "Conectores de alimentación", "text", False, []),
    ],
    ("components", "Memorias RAM"): [
        ("capacity_gb", "Capacidad (GB)", "number", True, []),
        ("ddr_type", "Tipo DDR", "choice", True, ["DDR4", "DDR5", "Otro"]),
        ("frequency_mhz", "Frecuencia (MHz)", "number", True, []),
        ("latency", "Latencia", "text", False, []),
        ("module_count", "Cantidad de módulos", "number", False, []),
        ("form_factor", "Formato", "choice", False, ["DIMM", "SO-DIMM", "Otro"]),
        ("voltage_v", "Voltaje (V)", "number", False, []),
        ("compatibility", "Compatibilidad", "text", False, []),
    ],
    ("components", "Almacenamiento"): [
        ("capacity_gb", "Capacidad (GB)", "number", True, []),
        ("drive_type", "Tipo de unidad", "choice", True, ["SSD", "HDD"]),
        ("technology", "Tecnología", "choice", True, ["SSD", "HDD"]),
        ("interface", "Interfaz", "choice", True, ["NVMe", "SATA", "Otro"]),
        ("form_factor", "Formato", "choice", True, ["M.2", "2.5 pulgadas", "3.5 pulgadas", "Otro"]),
        ("read_speed_mbps", "Velocidad de lectura (MB/s)", "number", False, []),
        ("write_speed_mbps", "Velocidad de escritura (MB/s)", "number", False, []),
        ("tbw", "Resistencia TBW", "number", False, []),
    ],
    ("components", "Fuentes de poder"): [
        ("power_w", "Potencia (W)", "number", True, []),
        ("certification", "Certificación", "choice", True, ["80 Plus White", "80 Plus Bronze", "80 Plus Gold", "80 Plus Platinum", "80 Plus Titanium", "Otra"]),
        ("modularity", "Modularidad", "choice", True, ["No modular", "Semi modular", "Modular"]),
        ("form_factor", "Formato", "text", False, []),
        ("connectors", "Conectores disponibles", "text", False, []),
        ("length_mm", "Longitud (mm)", "number", False, []),
        ("protections", "Protecciones eléctricas", "text", False, []),
    ],
    ("components", "Refrigeración y coolers"): [
        ("cooling_type", "Tipo", "choice", True, ["Aire", "Líquida"]),
        ("socket_compatibility", "Compatibilidad de sockets", "text", True, []),
        ("radiator_size_mm", "Tamaño del radiador (mm)", "number", True, []),
        ("dimensions", "Dimensiones", "text", False, []),
        ("fan_count", "Cantidad de ventiladores", "number", False, []),
        ("fan_speed_rpm", "Velocidad (RPM)", "number", False, []),
        ("noise_db", "Nivel de ruido (dB)", "number", False, []),
        ("connection", "Conexión", "text", False, []),
    ],
    ("components", "Gabinetes"): [
        ("form_factor", "Formato", "choice", True, ["Full Tower", "Mid Tower", "Mini Tower", "Otro"]),
        ("motherboard_compatibility", "Compatibilidad con placas madre", "text", True, []),
        ("dimensions", "Dimensiones", "text", False, []),
        ("gpu_max_length_mm", "Longitud máxima de GPU (mm)", "number", False, []),
        ("cooler_max_height_mm", "Altura máxima del cooler (mm)", "number", False, []),
        ("radiator_compatibility", "Compatibilidad con radiadores", "text", False, []),
        ("included_fans", "Ventiladores incluidos", "number", False, []),
        ("front_ports", "Puertos frontales", "text", False, []),
    ],
    ("components", "Ventiladores"): [
        ("fan_size_mm", "Tamaño (mm)", "number", True, []),
        ("fan_speed_rpm", "Velocidad (RPM)", "number", False, []),
        ("noise_db", "Nivel de ruido (dB)", "number", False, []),
        ("connection", "Conexión", "text", False, []),
        ("lighting", "Iluminación", "choice", False, ["Sin iluminación", "RGB", "ARGB", "Otro"]),
    ],
    ("components", "Otros componentes"): [
        ("compatibility", "Compatibilidad", "text", False, []),
        ("interface", "Interfaz", "text", False, []),
    ],
    ("peripherals", "Teclados"): [
        ("keyboard_type", "Tipo de teclado", "choice", True, ["Mecánico", "Membrana", "Híbrido", "Otro"]),
        ("form_factor", "Formato", "choice", True, ["Full size", "TKL", "75%", "65%", "60%", "Otro"]),
        ("layout", "Distribución", "choice", True, ["Español", "Inglés", "Otro"]),
        ("connection", "Tipo de conexión", "choice", True, ["Cableado", "Inalámbrico", "Bluetooth", "Otro"]),
        ("switch_type", "Tipo de switches", "text", False, []),
        ("lighting", "Iluminación", "choice", False, ["Sin iluminación", "RGB", "ARGB", "Otro"]),
        ("compatibility", "Compatibilidad", "text", False, []),
    ],
    ("peripherals", "Mouses"): [
        ("sensor", "Sensor", "text", False, []),
        ("dpi", "DPI", "number", True, []),
        ("weight_g", "Peso (g)", "number", False, []),
        ("connection", "Conexión", "choice", True, ["Cableado", "Inalámbrico", "Bluetooth", "Otro"]),
        ("switch_type", "Tipo de switches", "text", False, []),
        ("button_count", "Cantidad de botones", "number", False, []),
        ("shape", "Forma", "text", False, []),
        ("compatibility", "Compatibilidad", "text", False, []),
    ],
    ("peripherals", "Audífonos"): [
        ("headphone_type", "Tipo", "choice", True, ["Over-ear", "On-ear", "In-ear", "Otro"]),
        ("connection", "Conexión", "text", True, []),
        ("microphone", "Micrófono", "boolean", False, []),
        ("impedance_ohm", "Impedancia (Ω)", "number", False, []),
        ("frequency_response", "Respuesta de frecuencia", "text", False, []),
        ("sound", "Sonido", "text", False, []),
        ("compatibility", "Compatibilidad", "text", False, []),
    ],
    ("peripherals", "Controles y mandos"): [
        ("platform", "Plataforma compatible", "text", True, []),
        ("connection", "Conexión", "text", True, []),
        ("power_type", "Tipo de alimentación", "text", False, []),
        ("compatibility", "Compatibilidad", "text", False, []),
        ("special_features", "Características especiales", "text", False, []),
    ],
    ("peripherals", "Monitores"): [
        ("screen_size_in", "Tamaño (pulgadas)", "number", True, []),
        ("resolution", "Resolución", "choice", True, ["1920 × 1080", "2560 × 1440", "3840 × 2160", "Otro"]),
        ("panel_type", "Tipo de panel", "choice", True, ["IPS", "VA", "TN", "OLED", "Otro"]),
        ("refresh_rate_hz", "Frecuencia de actualización (Hz)", "number", True, []),
        ("response_ms", "Tiempo de respuesta (ms)", "number", False, []),
        ("adaptive_sync", "Sincronización adaptativa", "text", False, []),
        ("connectivity", "Conectividad", "text", False, []),
    ],
    ("peripherals", "Micrófonos"): [
        ("microphone_type", "Tipo", "choice", True, ["Dinámico", "Condensador", "Otro"]),
        ("connection", "Conexión", "text", True, []),
        ("polar_pattern", "Patrón polar", "text", False, []),
        ("frequency_response", "Frecuencia", "text", False, []),
        ("sensitivity", "Sensibilidad", "text", False, []),
        ("additional_features", "Características adicionales", "text", False, []),
    ],
    ("peripherals", "Mousepads"): [
        ("dimensions", "Dimensiones", "text", False, []),
        ("surface", "Superficie", "text", False, []),
        ("base", "Base", "text", False, []),
    ],
    ("peripherals", "Accesorios"): [
        ("accessory_type", "Tipo de accesorio", "text", False, []),
        ("connection", "Conexión", "text", False, []),
        ("compatibility", "Compatibilidad", "text", False, []),
    ],
    ("gaming-digital", "Recargas de juegos"): [
        ("platform", "Plataforma", "text", True, []),
        ("region", "Región", "text", True, []),
        ("denomination", "Denominación", "text", True, []),
        ("delivery_method", "Método de entrega", "text", False, []),
    ],
    ("gaming-digital", "Monedas virtuales"): [
        ("game", "Juego", "text", True, []),
        ("platform", "Plataforma", "text", True, []),
        ("region", "Región", "text", False, []),
        ("amount", "Cantidad", "number", False, []),
    ],
    ("gaming-digital", "Pases y membresías"): [
        ("platform", "Plataforma", "text", True, []),
        ("duration", "Duración", "text", False, []),
        ("region", "Región", "text", False, []),
    ],
    ("gaming-digital", "Servicios digitales"): [
        ("platform", "Plataforma", "text", False, []),
        ("service_type", "Tipo de servicio", "text", False, []),
        ("region", "Región", "text", False, []),
    ],
    ("gaming-digital", "Claves de juegos"): [
        ("platform", "Plataforma", "text", True, []),
        ("region", "Región", "text", True, []),
        ("edition", "Edición", "text", False, []),
        ("activation_method", "Método de activación", "text", False, []),
    ],
    ("gaming-digital", "Tarjetas y saldo digital"): [
        ("platform", "Plataforma", "text", True, []),
        ("region", "Región", "text", False, []),
        ("denomination", "Denominación", "text", True, []),
    ],
    ("computers", "Computadoras de escritorio"): [
        ("processor", "Procesador", "text", True, []),
        ("graphics_card", "Tarjeta gráfica", "text", True, []),
        ("motherboard", "Placa madre", "text", False, []),
        ("memory", "Memoria RAM", "text", True, []),
        ("storage", "Almacenamiento", "text", True, []),
        ("power_supply", "Fuente", "text", False, []),
        ("case", "Gabinete", "text", False, []),
        ("cooling", "Refrigeración", "text", False, []),
        ("operating_system", "Sistema operativo", "text", False, []),
        ("additional_components", "Componentes adicionales", "text", False, []),
    ],
    ("computers", "PC gamer"): [
        ("processor", "Procesador", "text", True, []),
        ("graphics_card", "Tarjeta gráfica", "text", True, []),
        ("motherboard", "Placa madre", "text", False, []),
        ("memory", "Memoria RAM", "text", True, []),
        ("storage", "Almacenamiento", "text", True, []),
        ("power_supply", "Fuente", "text", False, []),
        ("case", "Gabinete", "text", False, []),
        ("cooling", "Refrigeración", "text", False, []),
        ("operating_system", "Sistema operativo", "text", False, []),
        ("additional_components", "Componentes adicionales", "text", False, []),
    ],
    ("computers", "Equipos personalizados"): [
        ("processor", "Procesador", "text", False, []),
        ("graphics_card", "Tarjeta gráfica", "text", False, []),
        ("memory", "Memoria RAM", "text", False, []),
        ("storage", "Almacenamiento", "text", False, []),
        ("operating_system", "Sistema operativo", "text", False, []),
        ("additional_components", "Componentes adicionales", "text", False, []),
    ],
    ("computers", "Configuraciones de PC"): [
        ("processor", "Procesador", "text", False, []),
        ("graphics_card", "Tarjeta gráfica", "text", False, []),
        ("memory", "Memoria RAM", "text", False, []),
        ("storage", "Almacenamiento", "text", False, []),
        ("operating_system", "Sistema operativo", "text", False, []),
    ],
}


def seed_specifications(apps, schema_editor):
    Category = apps.get_model("store", "Category")
    CategorySpecification = apps.get_model("store", "CategorySpecification")
    database = schema_editor.connection.alias

    for (department_code, category_name), definitions in SPECIFICATIONS.items():
        category = Category.objects.using(database).filter(
            department__code=department_code, name=category_name, parent__isnull=True
        ).order_by("pk").first()
        if category is None:
            continue
        for position, (key, label, field_type, filterable, options) in enumerate(definitions):
            CategorySpecification.objects.using(database).get_or_create(
                category_id=category.pk,
                key=key,
                defaults={
                    "label": label,
                    "field_type": field_type,
                    "options": options,
                    "filterable": filterable,
                    "position": position,
                },
            )


class Migration(migrations.Migration):
    dependencies = [
        ("store", "0005_productimage_categoryspecification"),
    ]

    operations = [
        migrations.RunPython(seed_specifications, migrations.RunPython.noop),
    ]
