import re
import unicodedata
from collections import Counter
from decimal import Decimal, InvalidOperation, ROUND_CEILING


ROLE_ORDER = (
    "cpu", "motherboard", "ram", "gpu", "storage", "psu",
    "cooling", "case", "fans", "accessories",
)

ROLE_LABELS = {
    "cpu": "Procesador",
    "motherboard": "Tarjeta madre",
    "ram": "Memoria RAM",
    "gpu": "Tarjeta gráfica",
    "storage": "Almacenamiento",
    "psu": "Fuente de alimentación",
    "cooling": "Refrigeración",
    "case": "Gabinete",
    "fans": "Ventiladores",
    "accessories": "Periféricos",
}

MULTIPLE_ROLES = {"fans", "accessories"}


def normalize(value):
    value = unicodedata.normalize("NFKD", str(value or ""))
    return "".join(char for char in value if not unicodedata.combining(char)).casefold()


def product_role(product):
    if getattr(getattr(product, "department", None), "code", "") == "peripherals":
        return "accessories"
    category = normalize(product.category.name)
    parent = normalize(product.category.parent.name) if product.category.parent_id else ""
    combined = f"{category} {parent}".strip()
    if "procesador" in combined or "cpu" in combined:
        return "cpu"
    if "placa" in combined or "motherboard" in combined or "tarjeta madre" in combined:
        return "motherboard"
    if "memoria ram" in combined or "memorias ram" in combined or re.search(r"\bram\b", combined):
        return "ram"
    if "tarjeta grafica" in combined or "tarjetas graficas" in combined or re.search(r"\bgpu\b", combined):
        return "gpu"
    if "almacenamiento" in combined or "ssd" in combined or "nvme" in combined or "hdd" in combined:
        return "storage"
    if "fuente" in combined or re.search(r"\bpsu\b", combined):
        return "psu"
    if "refrigeracion" in combined or "cooler" in combined:
        return "cooling"
    if "gabinete" in combined or "chasis" in combined or re.search(r"\bcase\b", combined):
        return "case"
    if "ventilador" in combined:
        return "fans"
    if "accesorio" in combined or "otro componente" in combined or "otros componentes" in combined:
        return "accessories"
    return None


def _spec(product, *keys):
    specs = product.specs if isinstance(product.specs, dict) else {}
    normalized = {normalize(key).replace(" ", "_"): value for key, value in specs.items()}
    for key in keys:
        value = normalized.get(normalize(key).replace(" ", "_"))
        if value is not None and value != "":
            return value
    return None


def _number(value):
    if value is None or isinstance(value, bool):
        return None
    match = re.fullmatch(r"\s*(-?\d+(?:[.,]\d+)?)\s*([a-zA-Z%]*)\s*", str(value))
    if not match:
        return None
    try:
        number = Decimal(match.group(1).replace(",", "."))
    except InvalidOperation:
        return None
    if not number.is_finite():
        return None
    return number, normalize(match.group(2))


def _tokens(value):
    return {
        normalize(token).strip()
        for token in re.split(r"[,;/\n|]+", str(value or ""))
        if normalize(token).strip()
    }


def _connector_counts(value):
    counts = Counter()
    if not value:
        return counts
    for part in re.split(r"[,;\n]+", normalize(value)):
        text = part.strip()
        if not text:
            continue
        prefix = re.search(r"(\d+)\s*[x×]\s*", text)
        suffix = re.search(r"[x×]\s*(\d+)\s*$", text)
        count = int(prefix.group(1)) if prefix else int(suffix.group(1)) if suffix else 1
        if "12vhpwr" in text or "12v-2x6" in text or "12v 2x6" in text:
            counts["pcie_16pin"] += count
        elif "pcie" in text or "pci-e" in text or "gpu" in text:
            if re.search(r"6\s*\+\s*2", text) or re.search(r"8\s*[- ]?pin", text):
                counts["pcie_8pin"] += count
            elif re.search(r"6\s*[- ]?pin", text):
                counts["pcie_6pin"] += count
        elif "eps" in text or "cpu" in text:
            if re.search(r"4\s*\+\s*4", text) or re.search(r"8\s*[- ]?pin", text):
                counts["eps_8pin"] += count
            elif re.search(r"4\s*[- ]?pin", text):
                counts["eps_4pin"] += count
        elif "atx" in text or "motherboard" in text or "placa" in text:
            if re.search(r"24\s*[- ]?pin", text):
                counts["atx_24pin"] += count
    return counts


def _check(checks, level, code, message):
    checks.append({"level": level, "code": code, "message": message})


def _compare_exact(checks, left, right, code, label):
    if left is None or right is None:
        _check(checks, "warning", code, f"No se puede confirmar {label}: faltan datos en las fichas.")
    elif normalize(left) == normalize(right):
        _check(checks, "compatible", code, f"{label}: {left}, coincide.")
    else:
        _check(checks, "incompatible", code, f"{label}: {left} no coincide con {right}.")


def _check_connectors(checks, requirements, supply):
    if not requirements:
        _check(
            checks, "warning", "connectors_unknown",
            "Faltan datos de conectores requeridos para verificar la alimentación.",
        )
        return
    required = _connector_counts(requirements)
    available = _connector_counts(supply)
    if not required or not available:
        _check(
            checks, "warning", "connectors_unparsed",
            "Los conectores están descritos, pero el formato no permite compararlos con certeza.",
        )
        return
    missing = {
        connector: amount - available.get(connector, 0)
        for connector, amount in required.items()
        if available.get(connector, 0) < amount
    }
    if missing:
        names = ", ".join(
            f"{count} × {connector.replace('_', ' ')}"
            for connector, count in missing.items()
        )
        _check(
            checks, "incompatible", "connectors_missing",
            f"La fuente no registra suficientes conectores: {names}.",
        )
    else:
        _check(
            checks, "compatible", "connectors_ok",
            "La fuente registra los conectores requeridos.",
        )


def assess_configuration(selected):
    checks = []

    def first(role):
        items = selected.get(role, [])
        return items[0] if items else None

    cpu = first("cpu")
    board = first("motherboard")
    ram = first("ram")
    gpu = first("gpu")
    cooler = first("cooling")
    case = first("case")
    psu = first("psu")

    if cpu or board:
        if cpu and board:
            _compare_exact(
                checks, _spec(cpu, "socket"), _spec(board, "socket"),
                "cpu_socket", "El socket de CPU y tarjeta madre",
            )
            cpu_chipsets = _spec(cpu, "chipset_compatibility", "supported_chipsets")
            board_chipset = _spec(board, "chipset")
            if cpu_chipsets and board_chipset:
                supported = _tokens(cpu_chipsets)
                if normalize(board_chipset) in supported:
                    _check(checks, "compatible", "chipset", "El chipset coincide con los datos registrados.")
                else:
                    _check(checks, "incompatible", "chipset", f"El chipset {board_chipset} no figura entre los compatibles.")
            else:
                _check(checks, "warning", "chipset_unknown", "No hay datos suficientes para confirmar la compatibilidad del chipset.")
            generation = _spec(cpu, "family_generation", "generation")
            board_generations = _spec(board, "cpu_generation_compatibility", "processor_generation")
            if generation and board_generations:
                if normalize(generation) in _tokens(board_generations):
                    _check(checks, "compatible", "cpu_generation", "La generación de CPU coincide con los datos registrados.")
                else:
                    _check(checks, "incompatible", "cpu_generation", "La generación del procesador no figura como compatible con la tarjeta madre.")
            else:
                _check(checks, "warning", "cpu_generation_unknown", "No se puede confirmar la generación compatible ni posibles actualizaciones de BIOS.")
        else:
            _check(checks, "warning", "cpu_board_missing", "Selecciona procesador y tarjeta madre para comprobar el socket y la plataforma.")

    if ram or board:
        if ram and board:
            _compare_exact(
                checks, _spec(ram, "ddr_type", "memory_type"),
                _spec(board, "memory_type", "ddr_type"),
                "ram_type", "El tipo DDR de RAM y tarjeta madre",
            )
            capacity = _number(_spec(ram, "capacity_gb", "capacity"))
            maximum = _number(_spec(board, "max_ram_gb", "maximum_memory_gb"))
            if capacity and maximum and capacity[1] == maximum[1]:
                if capacity[0] <= maximum[0]:
                    _check(checks, "compatible", "ram_capacity", "La capacidad de RAM está dentro del máximo registrado.")
                else:
                    _check(checks, "incompatible", "ram_capacity", "La capacidad de RAM supera el máximo de la tarjeta madre.")
            else:
                _check(checks, "warning", "ram_capacity_unknown", "No se puede verificar la capacidad máxima de memoria.")
            modules = _number(_spec(ram, "module_count", "modules"))
            slots = _number(_spec(board, "ram_slots", "memory_slots"))
            if modules and slots:
                if modules[0] <= slots[0]:
                    _check(checks, "compatible", "ram_slots", "La cantidad de módulos cabe en las ranuras registradas.")
                else:
                    _check(checks, "incompatible", "ram_slots", "La cantidad de módulos supera las ranuras de la tarjeta madre.")
            else:
                _check(checks, "warning", "ram_slots_unknown", "No se puede verificar el número de módulos y ranuras.")
            frequency = _number(_spec(ram, "frequency_mhz", "memory_frequency_mhz"))
            max_frequency = _number(_spec(board, "max_memory_frequency_mhz", "memory_frequency_max"))
            if frequency and max_frequency and frequency[1] == max_frequency[1]:
                if frequency[0] <= max_frequency[0]:
                    _check(checks, "compatible", "ram_frequency", "La frecuencia está dentro del máximo registrado.")
                else:
                    _check(checks, "warning", "ram_frequency", "La frecuencia de RAM supera la admitida registrada; puede reducirse al límite de la tarjeta madre.")
            else:
                _check(checks, "warning", "ram_frequency_unknown", "No hay datos suficientes para confirmar las frecuencias compatibles.")
        else:
            _check(checks, "warning", "ram_board_missing", "Selecciona RAM y tarjeta madre para comprobar memoria y ranuras.")

    if board or case:
        if board and case:
            board_format = _spec(board, "form_factor", "motherboard_form_factor")
            case_formats = _spec(case, "motherboard_compatibility", "supported_motherboards")
            if board_format and case_formats:
                if normalize(board_format) in _tokens(case_formats):
                    _check(checks, "compatible", "board_case", "El formato de tarjeta madre figura como compatible con el gabinete.")
                else:
                    _check(checks, "incompatible", "board_case", f"El gabinete no registra compatibilidad con el formato {board_format}.")
            else:
                _check(checks, "warning", "board_case_unknown", "No se puede confirmar el formato de tarjeta madre admitido por el gabinete.")
        else:
            _check(checks, "warning", "board_case_missing", "Selecciona tarjeta madre y gabinete para comprobar el formato.")

    if gpu or case:
        if gpu and case:
            gpu_length = _number(_spec(gpu, "length_mm", "gpu_length_mm"))
            max_length = _number(_spec(case, "gpu_max_length_mm", "max_gpu_length_mm"))
            if gpu_length and max_length and gpu_length[1] == max_length[1]:
                if gpu_length[0] <= max_length[0]:
                    _check(checks, "compatible", "gpu_case", "La longitud de la GPU cabe según las dimensiones registradas.")
                else:
                    _check(checks, "incompatible", "gpu_case", "La GPU supera la longitud máxima admitida por el gabinete.")
            else:
                _check(checks, "warning", "gpu_case_unknown", "No se puede confirmar el espacio para la tarjeta gráfica.")
        else:
            _check(checks, "warning", "gpu_case_missing", "Selecciona tarjeta gráfica y gabinete para comprobar sus dimensiones.")

    if cpu or cooler:
        if cpu and cooler:
            cpu_socket = _spec(cpu, "socket")
            cooler_sockets = _spec(cooler, "socket_compatibility", "socket_support")
            if cpu_socket and cooler_sockets:
                if normalize(cpu_socket) in _tokens(cooler_sockets):
                    _check(checks, "compatible", "cooler_socket", "La refrigeración admite el socket del procesador.")
                else:
                    _check(checks, "incompatible", "cooler_socket", f"La refrigeración no registra compatibilidad con {cpu_socket}.")
            else:
                _check(checks, "warning", "cooler_socket_unknown", "No se puede confirmar el socket de la refrigeración.")
            height = _number(_spec(cooler, "height_mm", "cooler_height_mm"))
            max_height = _number(_spec(case, "cooler_max_height_mm")) if case else None
            if height and max_height and height[1] == max_height[1]:
                level = "compatible" if height[0] <= max_height[0] else "incompatible"
                message = (
                    "La altura del cooler cabe en el gabinete."
                    if level == "compatible"
                    else "La altura del cooler supera el espacio del gabinete."
                )
                _check(checks, level, "cooler_clearance", message)
            elif case:
                _check(checks, "warning", "cooler_clearance_unknown", "Faltan dimensiones para verificar el espacio de la refrigeración.")
        else:
            _check(checks, "warning", "cooler_cpu_missing", "Selecciona procesador y refrigeración para comprobar el socket.")

    cooling_type = normalize(_spec(cooler, "cooling_type")) if cooler else ""
    radiator = _number(_spec(cooler, "radiator_size_mm")) if cooler else None
    if cooler and case and (radiator or "liquid" in cooling_type or "liquida" in cooling_type):
        radiator_support = _spec(case, "radiator_compatibility")
        if radiator and radiator_support:
            supported_sizes = {
                match.group(1)
                for match in re.finditer(r"(\d{2,4})\s*mm", normalize(radiator_support))
            }
            if supported_sizes:
                if str(int(radiator[0])) in supported_sizes:
                    _check(checks, "compatible", "radiator_case", "El gabinete registra soporte para ese radiador.")
                else:
                    _check(checks, "incompatible", "radiator_case", "El tamaño del radiador no figura entre los admitidos por el gabinete.")
            else:
                _check(checks, "warning", "radiator_case_unknown", "La compatibilidad del radiador no se pudo interpretar con seguridad.")
        else:
            _check(checks, "warning", "radiator_case_unknown", "No hay datos suficientes para verificar radiador y gabinete.")

    power_products = [
        item
        for role, items in selected.items()
        if role not in ("psu", "accessories")
        for item in items
    ]
    known_power = []
    missing_power = []
    for product in power_products:
        value = _number(_spec(product, "tdp", "power_w", "consumption_w", "power_consumption_w"))
        if value and value[1] in ("", "w"):
            known_power.append(value[0])
        else:
            missing_power.append(product.name)
    estimated_power = sum(known_power, Decimal("0")) if known_power else None
    recommended_power = None
    if estimated_power is not None:
        recommended_power = int(
            ((estimated_power * Decimal("1.3")) / Decimal("50")).to_integral_value(
                rounding=ROUND_CEILING
            ) * 50
        )
        if missing_power:
            _check(
                checks, "warning", "power_incomplete",
                "Consumo parcial: faltan datos de potencia de " + ", ".join(missing_power) + ".",
            )
    elif power_products:
        _check(checks, "warning", "power_unknown", "No hay datos suficientes para estimar el consumo.")

    if power_products and not psu:
        _check(checks, "warning", "psu_missing", "Selecciona una fuente para comprobar potencia y conectores.")
    elif psu:
        psu_power = _number(_spec(psu, "power_w", "wattage"))
        if psu_power and recommended_power is not None and psu_power[0] < recommended_power:
            _check(checks, "incompatible", "psu_power", f"La fuente entrega {psu_power[0]} W; se recomiendan al menos {recommended_power} W con margen.")
        elif psu_power and recommended_power is not None:
            _check(checks, "compatible", "psu_power", f"La fuente supera la potencia recomendada de {recommended_power} W.")
        else:
            _check(checks, "warning", "psu_power_unknown", "No se puede verificar la potencia de la fuente y el margen recomendado.")
        requirements = []
        if gpu:
            requirements.append(_spec(gpu, "power_connectors"))
        if board:
            requirements.append(_spec(board, "power_connectors"))
        requirements = [value for value in requirements if value]
        supply = _spec(psu, "connectors")
        if requirements or gpu or board:
            _check_connectors(checks, ", ".join(requirements), supply)
        elif not supply:
            _check(checks, "warning", "psu_connectors_unknown", "No se han registrado conectores disponibles en la fuente.")

    if not checks and selected:
        _check(checks, "warning", "insufficient_data", "No hay suficientes especificaciones para confirmar la compatibilidad.")
    if not selected:
        _check(checks, "warning", "empty_build", "Selecciona componentes para comprobar la configuración.")

    status = (
        "incompatible" if any(item["level"] == "incompatible" for item in checks)
        else "warning" if any(item["level"] == "warning" for item in checks)
        else "compatible"
    )
    labels = {
        "compatible": "Compatible con los datos registrados",
        "warning": "Advertencias: compatibilidad no totalmente confirmada",
        "incompatible": "Incompatible: revisa los componentes",
    }
    return {
        "status": status,
        "label": labels[status],
        "checks": checks,
        "estimated_power_w": (
            format(estimated_power, "f") if estimated_power is not None else None
        ),
        "recommended_psu_w": recommended_power,
    }
