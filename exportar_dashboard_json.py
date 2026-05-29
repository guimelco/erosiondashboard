"""
=============================================================================
EXPORTADOR DE DATOS PARA DASHBOARD BSI
Genera: bsi_dashboard_data.json  ← leído por bsi_dashboard.html

Estructura del JSON por municipio:
{
  "nombre":        str,
  "idn":           float,   ← Métrica A · Balance Territorial
  "isp":           float,   ← Métrica C · Severidad Ponderada
  "ha_total":      float,   ← ha totales en transición (cambios + persistencias)
  "alerta":        "critico"|"alerta"|"moderado"|"recuperacion",
  "comp_2017":     { "1": %, "2": %, "3": %, "4": %, "5": % },
  "comp_2025":     { "1": %, "2": %, "3": %, "4": %, "5": % },
  "comp_delta":    { "1": Δ%, "2": Δ%, ... },   ← 2025 − 2017
  "origen_sd":     [ {nivel, nombre, color, ha, pct}, ... ]
}

NOTA sobre composición:
  comp_2017 → agrupa por columna ORIGEN  (incluye persistencias XX → mismo nivel)
  comp_2025 → agrupa por columna DESTINO (incluye persistencias mismo nivel → XX)
  Ambas representan la cobertura real de su año porque las persistencias
  (HISTO_11, HISTO_22, …) contabilizan los píxeles que no cambiaron.
=============================================================================
"""

import os, sys, json, datetime
import pandas as pd
import numpy as np

# =============================================================================
# BLOQUE 1 · ARCHIVOS
# =============================================================================

INPUT_FILE  = "D:/downloads/DataErosion/Scripts/BSI/municipios_bsi_input.xlsx"   # ← cambiar al nombre real del archivo
OUTPUT_DIR    = os.path.dirname(os.path.abspath(INPUT_FILE))
OUTPUT_JSON   = "D:/downloads/DataErosion/Scripts/BSI/bsi_dashboard_data.json"

PIXEL_A_HA    = 0.01
COL_MUNICIPIO = "NOMGEO"

ANIO_INICIO   = 2017
ANIO_FIN      = 2025
NOMBRE_REGION = "Nuevo León"
FUENTE_DATOS  = "Sentinel-2 · BSI 10m"

# Nivel destino para análisis de trazabilidad y Métrica C
CODIGO_DESTINO = 4

# =============================================================================
# BLOQUE 2 · UMBRALES DE ALERTA (sobre IDN normalizado)
# =============================================================================

UMBRAL_CRITICO    = 2.0    # IDN ≥ este valor → crítico
UMBRAL_ALERTA     = 1.0    # IDN ≥ este valor → alerta
UMBRAL_MODERADO   = 0.0    # IDN ≥ 0 y < UMBRAL_ALERTA → moderado
                            # IDN < 0 → recuperación

# =============================================================================
# BLOQUE 3 · DICCIONARIO BSI
# =============================================================================

BSI = {
    1: {"nombre": "Veg. Densa",        "color": "#1a7a3c", "degradacion": 1},
    2: {"nombre": "Veg. Escasa",        "color": "#8fc45c", "degradacion": 2},
    3: {"nombre": "Suelo Parcial",      "color": "#e8c84a", "degradacion": 3},
    4: {"nombre": "Suelo Muy Desnudo",  "color": "#c0622a", "degradacion": 4},
    5: {"nombre": "Área Urbana",        "color": "#6b6b6b", "degradacion": None},
}

NIVELES_NATURALES = [k for k, v in BSI.items() if v["degradacion"] is not None]

def nombre_bsi(c): return BSI.get(c, {}).get("nombre", f"Clase {c}")
def color_bsi(c):  return BSI.get(c, {}).get("color",  "#aaaaaa")

# =============================================================================
# FUNCIONES DE DATOS
# =============================================================================

def cargar_datos():
    if not os.path.exists(INPUT_FILE):
        sys.exit(f"[ERROR] No se encontró: '{INPUT_FILE}'")
    df = pd.read_excel(INPUT_FILE)
    cols_h = [c for c in df.columns if c.startswith("HISTO_")]
    df[cols_h] = df[cols_h].fillna(0) * PIXEL_A_HA
    print(f"[OK] {df.shape[0]} municipios · {len(cols_h)} columnas HISTO_")
    return df


def parsear_transiciones(df):
    """
    Convierte HISTO_<orig><dest> a formato largo.
    Incluye persistencias (HISTO_11, HISTO_22 …) — necesarias para composición.
    """
    cols_h = [c for c in df.columns if c.startswith("HISTO_")]
    rows = []
    for col in cols_h:
        cuerpo = col.replace("HISTO_", "")
        if len(cuerpo) != 2:
            continue
        try:
            # El plugin codifica HISTO_XY como: X = destino (2025), Y = origen (2017)
            # Es decir HISTO_12 → origen=2 (Veg. Escasa) → destino=1 (Veg. Densa)
            dest, orig = int(cuerpo[0]), int(cuerpo[1])
        except ValueError:
            continue
        if orig not in BSI or dest not in BSI:
            continue
        for _, row in df.iterrows():
            ha = row[col]
            if ha > 0:
                rows.append({
                    "municipio":   row[COL_MUNICIPIO],
                    "origen":      orig,   # estado 2017
                    "destino":     dest,   # estado 2025
                    "hectareas":   ha,
                    "persistencia": orig == dest,
                })
    largo = pd.DataFrame(rows)
    n_pers = largo["persistencia"].sum()
    n_camb = (~largo["persistencia"]).sum()
    print(f"[OK] Transiciones: {n_camb:,} cambios + {n_pers:,} persistencias "
          f"= {len(largo):,} registros totales")
    return largo


def calcular_idn(largo):
    """
    Métrica A — Balance Territorial.
    Solo usa cambios reales (excluye persistencias y Área Urbana).
    IDN = Σ ha × (destino − origen) / ha_total · normalizado por ha en transición.
    """
    mask = (~largo["persistencia"] &
            largo["origen"].isin(NIVELES_NATURALES) &
            largo["destino"].isin(NIVELES_NATURALES))
    sub = largo[mask].copy()
    sub["delta"]   = sub["destino"] - sub["origen"]
    sub["contrib"] = sub["hectareas"] * sub["delta"]
    r = sub.groupby("municipio").agg(
        idn_bruto   = ("contrib",   "sum"),
        ha_total    = ("hectareas", "sum"),
        ha_degrada  = ("contrib",   lambda x: float(x[x > 0].sum())),
        ha_recupera = ("contrib",   lambda x: float(abs(x[x < 0].sum()))),
    ).reset_index()
    r["idn"] = r.apply(
        lambda x: x["idn_bruto"] / x["ha_total"] if x["ha_total"] > 0 else 0,
        axis=1)
    return r


def calcular_isp(largo):
    """
    Métrica C — Severidad Ponderada hacia CODIGO_DESTINO.
    ISP = Σ ha × (destino − origen) solo para transiciones → nivel destino.
    """
    mask = ((largo["destino"] == CODIGO_DESTINO) &
            (~largo["persistencia"]) &
            (largo["origen"] != 5))
    sub = largo[mask].copy()
    sub["salto"]   = sub["destino"] - sub["origen"]
    sub["contrib"] = sub["hectareas"] * sub["salto"]
    r = sub.groupby("municipio").agg(
        isp_bruto = ("contrib",   "sum"),
        ha_total  = ("hectareas", "sum"),
    ).reset_index()
    r["isp"] = r.apply(
        lambda x: x["isp_bruto"] / x["ha_total"] if x["ha_total"] > 0 else 0,
        axis=1)
    return r[["municipio", "isp"]]


def composicion_anio(largo, anio: str) -> dict:
    """
    Calcula la composición porcentual de cobertura BSI para un año.

    anio="origen"  → estado 2017 (agrupa por columna origen, incl. persistencias)
    anio="destino" → estado 2025 (agrupa por columna destino, incl. persistencias)

    La lógica es:
      - El plugin codifica HISTO_XY como X=destino(2025), Y=origen(2017).
      - parsear_transiciones() ya corrige esto: campo "origen" = estado 2017,
        campo "destino" = estado 2025.
      - Para saber la composición de 2017: sumar ha por campo "origen".
      - Para saber la composición de 2025: sumar ha por campo "destino".
      - Las persistencias (origen==destino) se incluyen porque representan
        el territorio que no cambió.
    """
    col = "origen" if anio == "origen" else "destino"
    total_por_mun = largo.groupby("municipio")["hectareas"].sum()
    por_clase = (largo.groupby(["municipio", col])["hectareas"]
                 .sum().reset_index()
                 .rename(columns={col: "clase"}))

    result = {}
    for mun, grp in por_clase.groupby("municipio"):
        tot = total_por_mun[mun]
        result[mun] = {
            str(int(row["clase"])): round(float(row["hectareas"] / tot * 100), 1)
            if tot > 0 else 0.0
            for _, row in grp.iterrows()
        }
    return result


def calcular_delta(comp_2017: dict, comp_2025: dict) -> dict:
    """
    Diferencia porcentual por clase: comp_2025 − comp_2017.
    Positivo = esa clase ganó superficie.
    Negativo = esa clase perdió superficie.
    """
    municipios = set(comp_2017) | set(comp_2025)
    delta = {}
    for mun in municipios:
        c17 = comp_2017.get(mun, {})
        c25 = comp_2025.get(mun, {})
        clases = set(c17) | set(c25)
        delta[mun] = {
            cls: round(c25.get(cls, 0.0) - c17.get(cls, 0.0), 1)
            for cls in clases
        }
    return delta


def origen_degradacion(largo):
    """Para cada municipio: origen de los píxeles que llegaron a CODIGO_DESTINO."""
    mask = ((largo["destino"] == CODIGO_DESTINO) &
            (~largo["persistencia"]))
    sub  = largo[mask].copy()
    total_por_mun = sub.groupby("municipio")["hectareas"].sum()
    result = {}
    for mun, grp in sub.groupby("municipio"):
        tot = total_por_mun[mun]
        result[mun] = [
            {
                "nivel":  int(row["origen"]),
                "nombre": nombre_bsi(int(row["origen"])),
                "color":  color_bsi(int(row["origen"])),
                "ha":     round(float(row["hectareas"]), 2),
                "pct":    round(float(row["hectareas"] / tot * 100), 1)
                          if tot > 0 else 0.0,
            }
            for _, row in grp.sort_values("hectareas", ascending=False).iterrows()
        ]
    return result


def clasificar_alerta(idn):
    if idn >= UMBRAL_CRITICO:  return "critico"
    if idn >= UMBRAL_ALERTA:   return "alerta"
    if idn >= UMBRAL_MODERADO: return "moderado"
    return "recuperacion"


def comp_completa(comp_mun: dict) -> dict:
    """Rellena clases ausentes con 0.0 para que el JSON siempre tenga las 5 clases."""
    return {str(k): comp_mun.get(str(k), 0.0) for k in BSI.keys()}


# =============================================================================
# PIPELINE DE EXPORTACIÓN
# =============================================================================

def exportar_json():
    print("\n" + "="*58)
    print(f"  EXPORTADOR JSON · DASHBOARD BSI · {NOMBRE_REGION}")
    print(f"  Período: {ANIO_INICIO}–{ANIO_FIN} · Composición: ambos años")
    print("="*58 + "\n")

    df    = cargar_datos()
    largo = parsear_transiciones(df)

    print("\n[►] Métricas IDN e ISP...")
    df_idn = calcular_idn(largo)
    df_isp = calcular_isp(largo)

    print("[►] Composición 2017 (por origen, incl. persistencias)...")
    comp17 = composicion_anio(largo, "origen")

    print("[►] Composición 2025 (por destino, incl. persistencias)...")
    comp25 = composicion_anio(largo, "destino")

    print("[►] Calculando deltas 2017→2025...")
    delta  = calcular_delta(comp17, comp25)

    print("[►] Origen de degradación hacia nivel destino...")
    origen = origen_degradacion(largo)

    # Unir métricas
    merged = df_idn.merge(df_isp, on="municipio", how="outer").fillna(0)

    municipios_json = []
    for _, row in merged.sort_values("idn", ascending=False).iterrows():
        mun = row["municipio"]
        municipios_json.append({
            "nombre":      mun,
            "idn":         round(float(row["idn"]),      4),
            "isp":         round(float(row["isp"]),      4),
            "ha_total":    round(float(row["ha_total"]), 2),
            "ha_degrada":  round(float(row.get("ha_degrada",  0)), 2),
            "ha_recupera": round(float(row.get("ha_recupera", 0)), 2),
            "alerta":      clasificar_alerta(float(row["idn"])),
            "comp_2017":   comp_completa(comp17.get(mun, {})),
            "comp_2025":   comp_completa(comp25.get(mun, {})),
            "comp_delta":  comp_completa(delta.get(mun, {})),
            "origen_sd":   origen.get(mun, []),
        })

    payload = {
        "meta": {
            "region":       NOMBRE_REGION,
            "anio_inicio":  ANIO_INICIO,
            "anio_fin":     ANIO_FIN,
            "periodo":      f"{ANIO_INICIO}–{ANIO_FIN}",
            "fuente":       FUENTE_DATOS,
            "destino":      CODIGO_DESTINO,
            "generado":     datetime.datetime.now().strftime("%Y-%m-%d %H:%M"),
        },
        "umbrales": {
            "critico":  UMBRAL_CRITICO,
            "alerta":   UMBRAL_ALERTA,
            "moderado": UMBRAL_MODERADO,
        },
        "niveles_bsi": {
            str(k): {"nombre": v["nombre"], "color": v["color"]}
            for k, v in BSI.items()
        },
        "municipios": municipios_json,
    }

    ruta = os.path.join(OUTPUT_DIR, OUTPUT_JSON)
    with open(ruta, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)

    # Resumen consola
    cnts = {"critico":0,"alerta":0,"moderado":0,"recuperacion":0}
    for m in municipios_json: cnts[m["alerta"]] += 1

    print(f"\n[OK] JSON exportado: '{ruta}'")
    print(f"     {len(municipios_json)} municipios · "
          f"{cnts['critico']} críticos · {cnts['alerta']} en alerta · "
          f"{cnts['moderado']} moderados · {cnts['recuperacion']} en recuperación")

    # Muestra preview de un municipio como validación
    if municipios_json:
        m = municipios_json[0]
        print(f"\n── Preview: {m['nombre']} ──")
        print(f"  IDN: {m['idn']:+.4f}  |  ISP: {m['isp']:.4f}  |  Alerta: {m['alerta']}")
        print(f"  Composición 2017: { {k: f'{v}%' for k,v in m['comp_2017'].items() if v > 0} }")
        print(f"  Composición 2025: { {k: f'{v}%' for k,v in m['comp_2025'].items() if v > 0} }")
        print(f"  Δ 2017→2025:      { {k: f'{v:+.1f}%' for k,v in m['comp_delta'].items() if v != 0} }")

    print(f"\n  Archivos necesarios en la misma carpeta del dashboard:")
    print(f"  · {OUTPUT_JSON}")
    print(f"  · municipios_nl.geojson")
    print(f"  · bsi_overlay_2017.png + bsi_overlay_2017.pgw   (ráster 2017)")
    print(f"  · bsi_overlay_2025.png + bsi_overlay_2025.pgw   (ráster 2025)\n")
    return ruta


if __name__ == "__main__":
    exportar_json()
