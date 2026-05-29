"""
=============================================================================
ÍNDICE DE RIESGO DE EROSIÓN DE SUELO — NUEVO LEÓN
Marco IPCC / UNDRR: Riesgo = Peligro × Exposición × Vulnerabilidad

Fórmula:
  IR = P^0.40 × E^0.30 × V^0.30
  (exponentes = pesos, equivalente a producto ponderado geométrico)
  Cada componente normalizada a [0,1] antes de combinar.

Componentes y variables:
  PELIGRO (P) — intensidad y velocidad del proceso erosivo
    · IDN  — Índice de Degradación Neta (BSI)
    · ISP  — Índice de Severidad Ponderada (BSI)
    · SD25 — % suelo muy desnudo en 2025 (clase 4, composición destino)
    · ΔVeg — pérdida de vegetación densa 2017→2025 (delta negativo de clase 1)

  EXPOSICIÓN (E) — elementos socioeconómicos en la zona afectada
    · DenPob  — densidad poblacional (hab/ha)    [GeoPackage]
    · DenViv  — densidad de vivienda (viv/ha)     [GeoPackage]
    · DenBrut — densidad bruta por municipio      [GeoPackage]

  VULNERABILIDAD (V) — sensibilidad y capacidad adaptativa reducida
    · IMN_2020  — Índice de marginación normalizado (CONAPO 2020)
    · PO2SM     — % población con ingresos ≤ 2 SM
    · ANALF     — % población analfabeta (proxy capacidad adaptativa)
    · SBASC     — % sin educación básica
    · SD17      — % suelo muy desnudo 2017 (vulnerabilidad de partida)
    · VelCambio — velocidad de cambio anual (Δ clases / 8 años)

Salidas:
  · indice_riesgo_municipios.xlsx   — tabla completa con todas las variables
  · riesgo_ranking.png              — ranking IR con barras de componentes
  · riesgo_scatter.png              — scatter P vs E coloreado por V
  · riesgo_dashboard_data.json      — extensión del bsi_dashboard_data.json
=============================================================================
"""

import os, sys, json, datetime
import pandas as pd
import numpy as np
import matplotlib.pyplot as plt
import matplotlib.ticker as mticker
import matplotlib.patches as mpatches
from matplotlib.gridspec import GridSpec
import seaborn as sns
import warnings
warnings.filterwarnings("ignore")

# =============================================================================
# BLOQUE 1 · ARCHIVOS DE ENTRADA
# =============================================================================

# Archivo BSI (municipios con columnas HISTO_)
BSI_INPUT     = "D:/downloads/DataErosion/Scripts/BSI/municipios_bsi_input.xlsx"

# GeoPackage exportado a XLSX — nivel MANZANA
# Cada fila = una manzana con columna CVEGEO (ej. "1900400010381")
# Los primeros 5 dígitos de CVEGEO = clave de municipio (ej. "19004")
# El script agrega todas las manzanas al municipio correspondiente.
GPKG_INPUT    = "D:/downloads/DataErosion/Scripts/BSI/densidades_municipios.xlsx"
# Datos de marginación CONAPO
# Columnas esperadas: NOM_MUN, ANALF, SBASC, OVSDE, OVSEE, OVSAE,
#                     OVPT, VHAC, PL.5000, PO2SM, IM_2020, IMN_2020
CONAPO_INPUT  = "D:/downloads/DataErosion/Scripts/BSI/marginacion_conapo_2020.xlsx"

# Columna de nombre de municipio en cada archivo
COL_MUN_BSI    = "NOMGEO"   # nombre del municipio en BSI
COL_CVE_BSI    = "CVEGEO"   # clave geográfica en BSI (primeros 5 dígitos = municipio)
COL_CVE_GPKG   = "CVEGEO"   # clave geográfica en GeoPackage (nivel manzana)
COL_MUN_CONAPO = "NOM_MUN"  # nombre del municipio en CONAPO

# Número de dígitos del código de municipio dentro de CVEGEO
# CVEGEO manzana: "1900400010381" → primeros 5 = "19004" = municipio
CVE_MUN_DIGITOS = 5

# Carpeta de salida
OUTPUT_DIR = os.path.dirname(os.path.abspath(BSI_INPUT))

# =============================================================================
# BLOQUE 2 · PESOS Y FÓRMULA
# =============================================================================
# IR = P^W_P × E^W_E × V^W_V  (producto geométrico ponderado)
# Equivale a UNDRR multiplicativa con pesos como exponentes.

W_PELIGRO       = 0.40
W_EXPOSICION    = 0.30
W_VULNERABILIDAD= 0.30

# =============================================================================
# BLOQUE 3 · PESOS INTERNOS DE CADA COMPONENTE
# =============================================================================
# Dentro de cada componente, las variables se combinan con media ponderada.
# Deben sumar 1.0.

# Peligro
W_P = {
    "IDN":      0.35,   # balance territorial total
    "ISP":      0.30,   # severidad ponderada hacia suelo desnudo
    "SD25":     0.20,   # % suelo muy desnudo 2025
    "DELTA_VEG":0.15,   # pérdida de vegetación densa
}

# Exposición
W_E = {
    "DEN_POB":  1,   # densidad poblacional
}

# Vulnerabilidad
W_V = {
    "IMN_2020": 0.30,   # marginación normalizada CONAPO
    "PO2SM":    0.20,   # ingresos bajos
    "ANALF":    0.15,   # analfabetismo
    "SBASC":    0.15,   # sin educación básica
    "SD17":     0.10,   # suelo desnudo 2017 (vulnerabilidad de partida)
    "VEL_CAMBIO":0.10,  # velocidad de cambio anual
}

# =============================================================================
# BLOQUE 4 · BSI
# =============================================================================

BSI = {
    1: {"nombre": "Veg. Densa",       "color": "#1a7a3c", "degradacion": 1},
    2: {"nombre": "Veg. Escasa",       "color": "#8fc45c", "degradacion": 2},
    3: {"nombre": "Suelo Parcial",     "color": "#e8c84a", "degradacion": 3},
    4: {"nombre": "Suelo Muy Desnudo", "color": "#c0622a", "degradacion": 4},
    5: {"nombre": "Área Urbana",       "color": "#6b6b6b", "degradacion": None},
}
NIVELES_NATURALES = [k for k, v in BSI.items() if v["degradacion"] is not None]
PIXEL_A_HA = 0.01
ANIO_INICIO, ANIO_FIN = 2017, 2025
ANOS = ANIO_FIN - ANIO_INICIO  # 8 años

# =============================================================================
# BLOQUE 5 · PARÁMETROS VISUALES
# =============================================================================

DPI        = 300
FONT_FAMILY= "DejaVu Sans"
COLORES_IR = {
    "Bajo":      "#4E9E6E",
    "Moderado":  "#E8C44A",
    "Alto":      "#E87A2A",
    "Muy alto":  "#C0402A",
    "Crítico":   "#7A1A1A",
}

NOMBRES_REGION = "Nuevo León"
FUENTE_DATOS   = "Sentinel-2 · BSI 10m + CONAPO 2020"

# =============================================================================
# FUNCIONES DE CARGA
# =============================================================================

def cargar_bsi():
    if not os.path.exists(BSI_INPUT):
        sys.exit(f"[ERROR] BSI no encontrado: '{BSI_INPUT}'")
    df = pd.read_excel(BSI_INPUT)
    cols_h = [c for c in df.columns if c.startswith("HISTO_")]
    df[cols_h] = df[cols_h].fillna(0) * PIXEL_A_HA
    print(f"[OK] BSI: {df.shape[0]} municipios · {len(cols_h)} columnas HISTO_")
    return df


def _leer_conapo_raw():
    """
    Lee el Excel del CONAPO manejando headers en múltiples filas.
    Busca la fila que contiene los nombres de columnas reales
    (la que tiene 'CVE_MUN' o 'NOM_MUN') y la usa como encabezado.
    """
    if not os.path.exists(CONAPO_INPUT):
        sys.exit(f"[ERROR] CONAPO no encontrado: '{CONAPO_INPUT}'")

    # Intentar leer las primeras 10 filas para encontrar el header real
    preview = pd.read_excel(CONAPO_INPUT, header=None, nrows=10)
    header_row = None
    for i, row in preview.iterrows():
        vals = [str(v).strip().upper() for v in row.values]
        if any(k in vals for k in ["CVE_MUN","NOM_MUN","ANALF","IMN_2020","IM_2020"]):
            header_row = i
            break

    if header_row is None:
        # Fallback: usar primera fila como header
        header_row = 0
        print("  [AVISO] No se detectó fila de encabezado — usando fila 0")
    else:
        print(f"  [INFO] Header CONAPO detectado en fila {header_row}")

    df = pd.read_excel(CONAPO_INPUT, header=header_row)
    # Limpiar nombres de columnas
    df.columns = [str(c).strip() for c in df.columns]
    # Eliminar filas completamente vacías
    df = df.dropna(how="all").reset_index(drop=True)
    return df


def _construir_lookup_cve_nombre():
    """
    Construye un diccionario {cve_5digitos: nombre_municipio}
    usando el archivo CONAPO, que tiene CVE_ENT + CVE_MUN + NOM_MUN.
    La clave de 5 dígitos = CVE_ENT.zfill(2) + CVE_MUN.zfill(3)
    Ejemplo: CVE_ENT=19, CVE_MUN=6 → "19006"
    """
    df = _leer_conapo_raw()
    cols = df.columns.tolist()

    # Buscar columnas de clave de entidad y municipio
    col_ent = next((c for c in cols if str(c).upper() in
                    ["CVE_ENT","CVE_ENTIDAD","CLAVE_ENT","ENT"]), None)
    col_mun = next((c for c in cols if str(c).upper() in
                    ["CVE_MUN","CVE_MUNICIPIO","CLAVE_MUN","MUN"]), None)
    col_nom = next((c for c in cols if str(c).upper() in
                    ["NOM_MUN","NOMBRE_MUN","MUNICIPIO","NOM_MUNICIPIO"]), None)

    if col_nom is None:
        # Intentar encontrar por posición (CONAPO standard: ENT, NOM_ENT, MUN, NOM_MUN)
        for c in cols:
            sample = df[c].dropna().head(5).astype(str).tolist()
            if any(v.strip() in ["Nuevo León","NUEVO LEON","Nuevo Leon"] for v in sample):
                # Columna de nombre de entidad — la siguiente es nombre municipio
                idx = cols.index(c)
                if idx + 2 < len(cols):
                    col_nom = cols[idx + 2]
                break

    if col_nom is None:
        sys.exit("[ERROR] No se encontró columna de nombre de municipio en CONAPO.\n"
                 f"        Columnas disponibles: {cols}")

    print(f"  Columnas CONAPO usadas → ent: {col_ent} | mun: {col_mun} | nom: {col_nom}")

    lookup = {}
    skipped_ent = 0
    skipped_mun = 0
    for _, row in df.iterrows():
        nom = str(row[col_nom]).strip() if col_nom else None
        if not nom or nom in ("nan","None",""):
            continue

        if col_ent and col_mun:
            try:
                ent_raw = str(row[col_ent]).strip()
                mun_raw = str(row[col_mun]).strip()
                if ent_raw in ("nan","None",""):
                    skipped_ent += 1
                    continue
                if mun_raw in ("nan","None",""):
                    skipped_mun += 1
                    continue
                ent_int = int(float(ent_raw))
                mun_int = int(float(mun_raw))

                # CONAPO a veces guarda CVE_MUN como 4 dígitos (1001, 1002…)
                # que ya incluye una versión de la entidad. Si el valor supera 999
                # asumimos formato EEMM/EEMMM y nos quedamos con los últimos 3 dígitos.
                if mun_int > 999:
                    mun_int = mun_int % 1000

                ent = str(ent_int).zfill(2)
                mun = str(mun_int).zfill(3)
                cve = ent + mun
                lookup[cve] = nom
            except (ValueError, TypeError):
                continue

    print(f"  Lookup construido: {len(lookup)} entradas "
          f"(omitidos: ent={skipped_ent}, mun={skipped_mun})")
    if lookup:
        sample = list(lookup.items())[:3]
        print(f"  Muestra: {sample}")
    return lookup


def cargar_gpkg():
    """
    Carga el GeoPackage exportado a XLSX a nivel manzana.

    Estructura esperada:
      · CVEGEO  — clave geográfica de manzana  (ej. "1900400010381")
                  Los primeros CVE_MUN_DIGITOS dígitos identifican el municipio.
      · DEN_POB / DEN_VIV / DEN_BRUT — densidades a nivel manzana

    El script:
      1. Extrae el código de municipio (CVE_MUN) de CVEGEO.
      2. Construye la tabla de lookup CVE_MUN → NOMGEO desde el archivo BSI,
         que también tiene CVEGEO en el mismo formato.
      3. Agrega las manzanas por municipio usando media ponderada por superficie
         (o media simple si no hay columna de superficie).
      4. Devuelve un DataFrame con una fila por municipio y columnas DEN_POB,
         DEN_VIV, DEN_BRUT expresadas como promedio de sus manzanas.

    Nota sobre el promedio:
      Se usa MEDIA PONDERADA por superficie (columna "POBTOT" u otra que indique
      el tamaño de la manzana) si está disponible.  Si no, se usa MEDIA SIMPLE.
      Esto es correcto porque las densidades son ratios (hab/ha) — no sumas —
      y manzanas más grandes deben pesar más en el promedio municipal.
    """
    if not os.path.exists(GPKG_INPUT):
        sys.exit(
            f"[ERROR] GeoPackage/Excel no encontrado: '{GPKG_INPUT}'\n"
            f"        Exporta los atributos del .gpkg a .xlsx desde QGIS:\n"
            f"        Clic derecho en la capa → Export → Save Features As → XLSX"
        )

    df = pd.read_excel(GPKG_INPUT, dtype={COL_CVE_GPKG: str})
    print(f"[OK] GeoPackage cargado: {len(df):,} manzanas · {df.shape[1]} columnas")

    # ── 1. Verificar columna CVEGEO ──────────────────────────────────────────
    if COL_CVE_GPKG not in df.columns:
        candidatos = [c for c in df.columns if "CVE" in c.upper() or "GEO" in c.upper()]
        if candidatos:
            df = df.rename(columns={candidatos[0]: COL_CVE_GPKG})
            print(f"  [INFO] Columna CVEGEO detectada como: '{candidatos[0]}'")
        else:
            sys.exit(
                f"[ERROR] Columna '{COL_CVE_GPKG}' no encontrada.\n"
                f"        Columnas disponibles: {list(df.columns)}"
            )

    # Asegurar que CVEGEO sea string con ceros a la izquierda
    df[COL_CVE_GPKG] = df[COL_CVE_GPKG].astype(str).str.zfill(13)

    # ── 2. Extraer CVE_MUN (primeros N dígitos) ──────────────────────────────
    df["CVE_MUN"] = df[COL_CVE_GPKG].str[:CVE_MUN_DIGITOS]
    n_municipios_raw = df["CVE_MUN"].nunique()
    print(f"  Claves municipales únicas en GeoPackage: {n_municipios_raw}")

    # ── 3. Construir lookup CVE_MUN → NOMGEO desde CONAPO ───────────────────
    # El BSI solo tiene NOMGEO (nombre), no CVEGEO.
    # CONAPO sí tiene CVE_MUN (columna numérica de 3 dígitos) + NOM_MUN.
    # Construimos la clave de 5 dígitos como: "19" + CVE_MUN.zfill(3)
    # Ejemplo: CVE_ENT=19, CVE_MUN=4 → "19004" = Apodaca
    lookup = _construir_lookup_cve_nombre()
    print(f"  Lookup CONAPO: {len(lookup)} municipios con clave → nombre")

    # ── 4. Normalizar nombres de columnas de densidad ────────────────────────
    col_map = {}
    for posibles, destino in [
        # Densidad poblacional — incluye "dens-pobHA" del GeoPackage real
        (["dens-pobHA","dens_pobHA","DENS_POB_HA","DEN_POB","DENPOB",
          "DEN_HAB","DENSIDAD_POB","DENS_POB","den_pob","den_hab"], "DEN_POB"),
        # Densidad de vivienda — incluye "densVivHac" del GeoPackage real
        (["densVivHac","dens_VivHac","DENS_VIV_HAC","DEN_VIV","DENVIV",
          "DENSIDAD_VIV","DENS_VIV","den_viv","densidad_viv"],       "DEN_VIV"),
        # Densidad bruta — incluye "DENS_BRUT" del GeoPackage real
        (["DENS_BRUT","dens_brut","dens-filtr","dens_filtr","DEN_BRUT",
          "DENBRUT","DENSIDAD_BRUTA","den_brut","densidad_bruta"],    "DEN_BRUT"),
    ]:
        for p in posibles:
            # Comparación insensible a mayúsculas
            match = next((c for c in df.columns
                          if c.strip().lower() == p.strip().lower()), None)
            if match:
                col_map[match] = destino
                break
    df = df.rename(columns=col_map)

    cols_densidad = [c for c in ["DEN_POB","DEN_VIV","DEN_BRUT"] if c in df.columns]
    cols_ausentes = [c for c in ["DEN_POB","DEN_VIV","DEN_BRUT"] if c not in df.columns]
    if cols_ausentes:
        print(f"  [AVISO] Columnas de densidad no encontradas: {cols_ausentes}")
        print(f"          Columnas disponibles: {[c for c in df.columns if c not in [COL_CVE_GPKG,'CVE_MUN']]}")
        for c in cols_ausentes:
            df[c] = 0.0
        cols_densidad = ["DEN_POB","DEN_VIV","DEN_BRUT"]

    # Convertir a numérico y rellenar nulos con 0
    for c in cols_densidad:
        df[c] = pd.to_numeric(df[c], errors="coerce").fillna(0)

    # ── 5. Columna de peso para promedio ponderado ───────────────────────────
    # Usamos POBTOT (población total de la manzana) como peso si existe,
    # porque refleja el tamaño relativo de la manzana en el municipio.
    # Si no existe, usamos peso uniforme (media simple).
    col_peso = None
    for candidato in ["AREA_","AREA","pob+64","POB_64","POBTOT","POB_TOT","POPTOT","POBLACION","POB"]:
        match = next((c for c in df.columns
                      if c.strip().lower() == candidato.strip().lower()), None)
        if match:
            col_peso = match
            break

    if col_peso:
        df[col_peso] = pd.to_numeric(df[col_peso], errors="coerce").fillna(0)
        print(f"  [OK] Promedio ponderado por: '{col_peso}'")
    else:
        df["_peso_uniforme"] = 1.0
        col_peso = "_peso_uniforme"
        print(f"  [INFO] Sin columna de peso — usando media simple por municipio")

    # ── 6. Agregar manzanas → municipio (promedio ponderado) ─────────────────
    def promedio_ponderado(grupo):
        pesos = grupo[col_peso]
        total_peso = pesos.sum()
        if total_peso == 0:
            return pd.Series({c: grupo[c].mean() for c in cols_densidad})
        return pd.Series({
            c: (grupo[c] * pesos).sum() / total_peso
            for c in cols_densidad
        })

    agg = df.groupby("CVE_MUN").apply(promedio_ponderado).reset_index()
    n_manzanas_por_mun = df.groupby("CVE_MUN").size().rename("n_manzanas")
    agg = agg.merge(n_manzanas_por_mun, on="CVE_MUN", how="left")

    # ── 7. Agregar nombre de municipio ───────────────────────────────────────
    # Diagnóstico antes del mapeo
    print(f"  [DEBUG] Tipos: agg.CVE_MUN dtype={agg['CVE_MUN'].dtype}, "
          f"lookup tiene {len(lookup)} claves")
    if len(lookup) > 0:
        ejemplo_lk = list(lookup.items())[:3]
        print(f"  [DEBUG] Muestra lookup: {ejemplo_lk}")
    print(f"  [DEBUG] Claves agg (primeras 3): {agg['CVE_MUN'].head(3).tolist()}")

    # Forzar que ambas claves sean str
    agg["CVE_MUN"] = agg["CVE_MUN"].astype(str).str.strip()
    lookup_str = {str(k).strip(): v for k, v in lookup.items()}

    agg["municipio"] = agg["CVE_MUN"].map(lookup_str)
    sin_nombre = agg["municipio"].isna().sum()
    if sin_nombre > 0:
        claves_sin = agg.loc[agg["municipio"].isna(), "CVE_MUN"].tolist()
        print(f"  [AVISO] {sin_nombre}/{len(agg)} claves sin match en lookup CONAPO:")
        print(f"          Claves GPKG: {claves_sin[:5]}{'…' if len(claves_sin)>5 else ''}")
        print(f"          Claves CONAPO: {sorted(lookup_str.keys())[:5]}")

        # Fallback: intentar usando solo los últimos 3 dígitos como CVE_MUN
        if all(len(c) == 5 for c in claves_sin):
            print(f"  [INTENTO] Probando match con últimos 3 dígitos (CVE_MUN sin entidad)...")
            lookup_mun3 = {}
            for cve5, nom in lookup_str.items():
                if len(cve5) == 5:
                    lookup_mun3[cve5[-3:]] = nom
            agg["municipio"] = agg["CVE_MUN"].str[-3:].map(lookup_mun3)
            sin_nombre2 = agg["municipio"].isna().sum()
            print(f"  [INTENTO] Match por 3 dígitos: "
                  f"{len(agg) - sin_nombre2}/{len(agg)} resueltos")

        agg = agg.dropna(subset=["municipio"])

    # ── 8. Resumen ────────────────────────────────────────────────────────────
    print(f"[OK] Densidades agregadas: {len(agg)} municipios")
    for _, row in agg.iterrows():
        print(f"  {row['municipio']:<30} "
              f"DenPob={row['DEN_POB']:>8.2f} "
              f"DenViv={row['DEN_VIV']:>8.2f} "
              f"DenBrut={row['DEN_BRUT']:>8.2f}  "
              f"({int(row['n_manzanas'])} manzanas)")

    return agg[["municipio","DEN_POB","DEN_VIV","DEN_BRUT"]]


def cargar_conapo():
    """
    Lee el Excel de marginación CONAPO, detectando automáticamente
    el header aunque esté en filas 1, 2 o 3 (formato típico CONAPO).
    Mapea columnas al estándar interno: ANALF, SBASC, PO2SM, IMN_2020.
    """
    df = _leer_conapo_raw()
    cols = df.columns.tolist()

    # Mapa flexible: nombre estándar → posibles nombres en el archivo
    ALIAS = {
        "municipio": ["NOM_MUN","NOMBRE_MUN","MUNICIPIO","NOM_MUNICIPIO"],
        "ANALF":     ["ANALF","% ANALF","ANALFABETA","P_ANALF"],
        "SBASC":     ["SBASC","SIN_BASICA","% SBASC","P_SBASC"],
        "PO2SM":     ["PO2SM","P_2SM","% 2SM","2_SALARIOS","PO2_SM"],
        "IMN_2020":  ["IMN_2020","IMN","INDICE_MARG_NORM","IM_NORM","IMN2020"],
    }

    col_map = {}
    for dest, candidatos in ALIAS.items():
        for cand in candidatos:
            # Comparación sin importar mayúsculas ni espacios
            match = next((c for c in cols
                          if str(c).strip().upper() == cand.upper()), None)
            if match:
                col_map[match] = dest
                break
        if dest not in col_map.values():
            # Segundo intento: columna que CONTENGA el candidato
            for cand in candidatos:
                match = next((c for c in cols
                              if cand.upper() in str(c).strip().upper()), None)
                if match:
                    col_map[match] = dest
                    break

    df = df.rename(columns=col_map)

    # Verificar que tenemos lo mínimo necesario
    required = ["municipio", "ANALF", "SBASC", "PO2SM", "IMN_2020"]
    missing  = [r for r in required if r not in df.columns]
    if missing:
        # Último recurso: mapeo posicional estándar CONAPO
        # Orden típico: CVE_ENT NOM_ENT CVE_MUN NOM_MUN POB_TOT ANALF SBASC
        #               OVSDE OVSEE OVSAE OVPT VHAC PL5000 PO2SM IM_2020 GM_2020 IMN_2020
        std_order = ["CVE_ENT","NOM_ENT","CVE_MUN","NOM_MUN","POB_TOT",
                     "ANALF","SBASC","OVSDE","OVSEE","OVSAE","OVPT",
                     "VHAC","PL5000","PO2SM","IM_2020","GM_2020","IMN_2020"]
        if len(cols) >= len(std_order):
            pos_map = {cols[i]: std_order[i] for i in range(min(len(cols),len(std_order)))}
            df = df.rename(columns=pos_map)
            # Renombrar municipio
            if "NOM_MUN" in df.columns:
                df = df.rename(columns={"NOM_MUN": "municipio"})
            missing2 = [r for r in required if r not in df.columns]
            if missing2:
                sys.exit(
                    f"[ERROR] Columnas CONAPO faltantes incluso con mapeo posicional: {missing2}\n"
                    f"        Columnas del archivo: {cols}\n"
                    f"        Verifica que el archivo tenga el formato estándar CONAPO 2020."
                )
            print(f"  [INFO] Headers CONAPO resueltos por posición estándar")
        else:
            sys.exit(
                f"[ERROR] Columnas CONAPO faltantes: {missing}\n"
                f"        Columnas disponibles: {cols}\n"
                f"        Asegúrate de que el archivo tenga al menos una fila de encabezados."
            )

    # Filtrar solo Nuevo León si el archivo tiene todo México
    if "CVE_ENT" in df.columns:
        df["CVE_ENT"] = pd.to_numeric(df["CVE_ENT"], errors="coerce")
        nl = df[df["CVE_ENT"] == 19].copy()
        if len(nl) > 0:
            df = nl
            print(f"  [INFO] Filtrado a Nuevo León (CVE_ENT=19): {len(df)} municipios")

    # Convertir columnas numéricas
    for col in ["ANALF","SBASC","PO2SM","IMN_2020"]:
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce").fillna(0)

    df = df[df["municipio"].notna()].copy()
    df["municipio"] = df["municipio"].astype(str).str.strip()

    result = df[["municipio","ANALF","SBASC","PO2SM","IMN_2020"]].copy()
    print(f"[OK] CONAPO: {len(result)} municipios · columnas: ANALF, SBASC, PO2SM, IMN_2020")
    return result


# =============================================================================
# FUNCIONES BSI
# =============================================================================

def parsear_transiciones(df_bsi):
    cols_h = [c for c in df_bsi.columns if c.startswith("HISTO_")]
    rows = []
    for col in cols_h:
        cuerpo = col.replace("HISTO_", "")
        if len(cuerpo) != 2:
            continue
        try:
            dest, orig = int(cuerpo[0]), int(cuerpo[1])  # plugin: HISTO_XY → X=dest, Y=orig
        except ValueError:
            continue
        if orig not in BSI or dest not in BSI:
            continue
        for _, row in df_bsi.iterrows():
            ha = row[col]
            if ha > 0:
                rows.append({"municipio": row[COL_MUN_BSI],
                             "origen": orig, "destino": dest,
                             "hectareas": ha, "persistencia": orig == dest})
    return pd.DataFrame(rows)


def calcular_metricas_bsi(largo):
    # IDN
    mask_idn = (~largo["persistencia"] &
                largo["origen"].isin(NIVELES_NATURALES) &
                largo["destino"].isin(NIVELES_NATURALES))
    sub = largo[mask_idn].copy()
    sub["delta"]   = sub["destino"] - sub["origen"]
    sub["contrib"] = sub["hectareas"] * sub["delta"]
    idn = sub.groupby("municipio").agg(
        idn_bruto=("contrib","sum"), ha_total=("hectareas","sum")).reset_index()
    idn["IDN"] = idn.apply(
        lambda r: r["idn_bruto"]/r["ha_total"] if r["ha_total"]>0 else 0, axis=1)

    # ISP
    mask_isp = ((largo["destino"]==4) & (~largo["persistencia"]) & (largo["origen"]!=5))
    sub2 = largo[mask_isp].copy()
    sub2["salto"]  = sub2["destino"] - sub2["origen"]
    sub2["contrib"] = sub2["hectareas"] * sub2["salto"]
    isp = sub2.groupby("municipio").agg(
        isp_bruto=("contrib","sum"), ha_isp=("hectareas","sum")).reset_index()
    isp["ISP"] = isp.apply(
        lambda r: r["isp_bruto"]/r["ha_isp"] if r["ha_isp"]>0 else 0, axis=1)

    # Composición 2017 (por origen) y 2025 (por destino)
    total = largo.groupby("municipio")["hectareas"].sum()

    def comp_col(col):
        p = largo.groupby(["municipio", col])["hectareas"].sum().reset_index()
        p["pct"] = p.apply(
            lambda r: r["hectareas"]/total[r["municipio"]]*100
            if r["municipio"] in total else 0, axis=1)
        return p

    comp17 = comp_col("origen")
    comp25 = comp_col("destino")

    def get_pct(comp_df, col, clase):
        sub = comp_df[comp_df[col]==clase].set_index("municipio")["pct"]
        return sub

    # % Suelo Muy Desnudo 2017 y 2025
    sd17 = get_pct(comp17, "origen",  4).rename("SD17")
    sd25 = get_pct(comp25, "destino", 4).rename("SD25")

    # % Vegetación Densa 2017 y 2025 → delta
    vd17 = get_pct(comp17, "origen",  1).rename("VD17")
    vd25 = get_pct(comp25, "destino", 1).rename("VD25")

    bsi_df = (idn[["municipio","IDN","ha_total"]]
              .merge(isp[["municipio","ISP"]], on="municipio", how="outer")
              .join(sd17, on="municipio")
              .join(sd25, on="municipio")
              .join(vd17, on="municipio")
              .join(vd25, on="municipio")
              .fillna(0))

    # Pérdida de vegetación densa (valor positivo = pérdida)
    bsi_df["DELTA_VEG"] = (bsi_df["VD17"] - bsi_df["VD25"]).clip(lower=0)
    # Velocidad de cambio anual normalizada
    bsi_df["VEL_CAMBIO"] = bsi_df["DELTA_VEG"] / ANOS
    return bsi_df


# =============================================================================
# NORMALIZACIÓN
# =============================================================================

def normalizar_minmax(series: pd.Series) -> pd.Series:
    """Min-Max normalización robusta [0, 1]. Maneja series constantes."""
    mn, mx = series.min(), series.max()
    if mx - mn < 1e-10:
        return pd.Series(0.5, index=series.index)
    return (series - mn) / (mx - mn)


def componente_ponderada(df, pesos: dict) -> pd.Series:
    """Media ponderada de columnas normalizadas."""
    total_peso = sum(pesos.values())
    resultado  = pd.Series(0.0, index=df.index)
    for col, w in pesos.items():
        if col in df.columns:
            resultado += normalizar_minmax(df[col].fillna(0)) * (w / total_peso)
        else:
            print(f"  [AVISO] Variable '{col}' no encontrada, se omite del cálculo.")
    return resultado


# =============================================================================
# CLASIFICACIÓN
# =============================================================================

def clasificar_ir(ir: float) -> str:
    if ir >= 0.80: return "Crítico"
    if ir >= 0.60: return "Muy alto"
    if ir >= 0.40: return "Alto"
    if ir >= 0.20: return "Moderado"
    return "Bajo"


# =============================================================================
# VISUALIZACIONES
# =============================================================================

def aplicar_estilo():
    sns.set_theme(style="whitegrid", context="talk", font=FONT_FAMILY)
    plt.rcParams.update({
        "axes.spines.top":   False,
        "axes.spines.right": False,
        "grid.alpha":        0.3,
        "grid.linestyle":    "--",
    })


def graficar_ranking(df_ir: pd.DataFrame) -> str:
    """
    Ranking horizontal con barras apiladas P/E/V.
    Cada barra = contribución ponderada de cada componente al IR total.
    """
    aplicar_estilo()
    top = df_ir.sort_values("IR", ascending=False).head(15).copy()
    n   = len(top)
    fig, ax = plt.subplots(figsize=(13, max(6, n * 0.55)))

    # Contribuciones relativas proporcionales al IR
    # contrib_X = P^W_P : descomposición aditiva logarítmica
    # Para visualización usamos la participación porcentual de cada comp. pesada
    top["c_P"] = top["P"] * W_PELIGRO
    top["c_E"] = top["E"] * W_EXPOSICION
    top["c_V"] = top["V"] * W_VULNERABILIDAD
    total_c    = top["c_P"] + top["c_E"] + top["c_V"]
    top["c_P"] = top["c_P"] / total_c * top["IR"]
    top["c_E"] = top["c_E"] / total_c * top["IR"]
    top["c_V"] = top["c_V"] / total_c * top["IR"]

    c_p = "#C0402A"  # peligro
    c_e = "#E8A42A"  # exposición
    c_v = "#534AB7"  # vulnerabilidad

    ax.barh(top["municipio"], top["c_P"], color=c_p, height=0.65,
            label="Peligro", edgecolor="white", linewidth=0.3)
    ax.barh(top["municipio"], top["c_E"], left=top["c_P"], color=c_e,
            height=0.65, label="Exposición", edgecolor="white", linewidth=0.3)
    ax.barh(top["municipio"], top["c_V"], left=top["c_P"]+top["c_E"],
            color=c_v, height=0.65, label="Vulnerabilidad",
            edgecolor="white", linewidth=0.3)

    # Etiqueta IR total + clasificación
    for _, row in top.iterrows():
        clr = COLORES_IR.get(row["clasificacion"], "#555")
        ax.text(row["IR"] + 0.012, top.index.get_loc(row.name)
                if hasattr(top.index.get_loc(row.name), "__int__") else
                list(top["municipio"]).index(row["municipio"]),
                f"{row['IR']:.3f}  {row['clasificacion']}",
                va="center", ha="left", fontsize=9, color=clr, fontweight="semibold")

    ax.set_xlim(0, 1.28)
    ax.xaxis.set_major_formatter(mticker.FuncFormatter(lambda x, _: f"{x:.1f}"))
    ax.set_xlabel("Índice de Riesgo (IR) normalizado [0–1]", fontsize=11, color="#444")
    ax.invert_yaxis()
    ax.set_title(
        f"Índice de Riesgo de Erosión de Suelo\n{NOMBRES_REGION} · {ANIO_INICIO}–{ANIO_FIN}",
        fontsize=13, fontweight="bold", pad=14, color="#1a1a1a")
    ax.text(0.5, 1.002,
            f"IR = P^{W_PELIGRO} × E^{W_EXPOSICION} × V^{W_VULNERABILIDAD} · "
            f"Barras = contribución de cada componente · {FUENTE_DATOS}",
            transform=ax.transAxes, ha="center", fontsize=8.5,
            color="#555", style="italic")
    ax.legend(loc="lower right", fontsize=9, frameon=True, framealpha=0.9)

    plt.tight_layout()
    ruta = os.path.join(OUTPUT_DIR, "riesgo_ranking.png")
    fig.savefig(ruta, dpi=DPI, bbox_inches="tight")
    plt.close(fig)
    print(f"  [OK] Ranking → '{ruta}'")
    return ruta


def graficar_scatter(df_ir: pd.DataFrame) -> str:
    """
    Scatter Peligro vs Exposición, tamaño = IR, color = Vulnerabilidad.
    Cuadrantes con interpretación de gestión.
    """
    aplicar_estilo()
    fig, ax = plt.subplots(figsize=(11, 8))

    scatter = ax.scatter(
        df_ir["P"], df_ir["E"],
        s   = df_ir["IR"] * 800 + 40,
        c   = df_ir["V"],
        cmap= "YlOrRd",
        alpha= 0.82,
        edgecolors= "white",
        linewidths= 0.6,
    )
    cbar = plt.colorbar(scatter, ax=ax, shrink=0.65, pad=0.02)
    cbar.set_label("Vulnerabilidad (V)", fontsize=10)

    # Etiquetas de municipios con IR alto
    umbral_label = df_ir["IR"].quantile(0.6)
    for _, row in df_ir.iterrows():
        if row["IR"] >= umbral_label:
            ax.annotate(
                row["municipio"],
                (row["P"], row["E"]),
                xytext=(6, 4), textcoords="offset points",
                fontsize=8, color="#1a1a1a",
                bbox=dict(boxstyle="round,pad=0.2", fc="white",
                          ec="none", alpha=0.7)
            )

    # Líneas de mediana para cuadrantes
    med_p = df_ir["P"].median()
    med_e = df_ir["E"].median()
    ax.axvline(med_p, color="#bbb", linewidth=0.8, linestyle="--")
    ax.axhline(med_e, color="#bbb", linewidth=0.8, linestyle="--")

    # Etiquetas de cuadrantes
    pad = 0.02
    ax.text(med_p - pad, 1.0 - pad, "Alto peligro\nbaja exposición",
            ha="right", va="top", fontsize=8, color="#888",
            style="italic", transform=ax.get_xaxis_transform())
    ax.text(med_p + pad, 1.0 - pad, "Alto peligro\nalta exposición ⚠",
            ha="left",  va="top", fontsize=8, color="#C04828",
            style="italic", fontweight="bold",
            transform=ax.get_xaxis_transform())

    ax.set_xlabel("Peligro (P) normalizado", fontsize=11, color="#444")
    ax.set_ylabel("Exposición (E) normalizada", fontsize=11, color="#444")
    ax.set_xlim(-0.05, 1.15)
    ax.set_ylim(-0.05, 1.15)
    ax.set_title(
        f"Peligro vs Exposición · {NOMBRES_REGION} · {ANIO_INICIO}–{ANIO_FIN}\n"
        f"Tamaño = IR · Color = Vulnerabilidad",
        fontsize=12, fontweight="bold", pad=12, color="#1a1a1a")
    ax.text(0.5, -0.10,
            f"Cuadrante superior-derecho = prioridad de intervención · {FUENTE_DATOS}",
            transform=ax.transAxes, ha="center", fontsize=8.5, color="#555", style="italic")

    plt.tight_layout()
    ruta = os.path.join(OUTPUT_DIR, "riesgo_scatter.png")
    fig.savefig(ruta, dpi=DPI, bbox_inches="tight")
    plt.close(fig)
    print(f"  [OK] Scatter → '{ruta}'")
    return ruta


def exportar_json(df_ir: pd.DataFrame) -> str:
    """
    Extiende bsi_dashboard_data.json con el índice de riesgo.
    Si no existe, crea un JSON independiente.
    """
    riesgo_dict = {
        row["municipio"]: {
            "IR":           round(row["IR"], 4),
            "P":            round(row["P"],  4),
            "E":            round(row["E"],  4),
            "V":            round(row["V"],  4),
            "clasificacion": row["clasificacion"],
        }
        for _, row in df_ir.iterrows()
    }

    bsi_json_path = os.path.join(OUTPUT_DIR, "bsi_dashboard_data.json")
    if os.path.exists(bsi_json_path):
        with open(bsi_json_path, encoding="utf-8") as f:
            payload = json.load(f)
        for mun in payload.get("municipios", []):
            nombre = mun["nombre"]
            if nombre in riesgo_dict:
                mun["riesgo"] = riesgo_dict[nombre]
        payload["meta"]["riesgo_generado"] = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
        payload["meta"]["pesos_ir"] = {"P": W_PELIGRO, "E": W_EXPOSICION, "V": W_VULNERABILIDAD}
        with open(bsi_json_path, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)
        print(f"  [OK] JSON actualizado: '{bsi_json_path}'")
        return bsi_json_path
    else:
        # JSON independiente
        out = {
            "meta": {
                "region": NOMBRES_REGION,
                "periodo": f"{ANIO_INICIO}–{ANIO_FIN}",
                "fuente": FUENTE_DATOS,
                "pesos": {"P": W_PELIGRO, "E": W_EXPOSICION, "V": W_VULNERABILIDAD},
                "generado": datetime.datetime.now().strftime("%Y-%m-%d %H:%M"),
            },
            "municipios": [
                {
                    "nombre": row["municipio"],
                    "IR": round(row["IR"], 4),
                    "P":  round(row["P"],  4),
                    "E":  round(row["E"],  4),
                    "V":  round(row["V"],  4),
                    "clasificacion": row["clasificacion"],
                }
                for _, row in df_ir.iterrows()
            ]
        }
        ruta = os.path.join(OUTPUT_DIR, "riesgo_dashboard_data.json")
        with open(ruta, "w", encoding="utf-8") as f:
            json.dump(out, f, ensure_ascii=False, indent=2)
        print(f"  [OK] JSON independiente: '{ruta}'")
        return ruta


# =============================================================================
# PIPELINE PRINCIPAL
# =============================================================================

def main():
    print("\n" + "="*62)
    print(f"  ÍNDICE DE RIESGO DE EROSIÓN · {NOMBRES_REGION} · IPCC/UNDRR")
    print(f"  IR = P^{W_PELIGRO} × E^{W_EXPOSICION} × V^{W_VULNERABILIDAD}")
    print("="*62 + "\n")

    # 1. Cargar datos
    df_bsi    = cargar_bsi()
    df_gpkg   = cargar_gpkg()
    df_conapo = cargar_conapo()

    # 2. Calcular métricas BSI
    print("[►] Calculando métricas BSI...")
    largo  = parsear_transiciones(df_bsi)
    df_bsi_m = calcular_metricas_bsi(largo)

    # 3. Unir todas las fuentes
    print("[►] Uniendo fuentes de datos...")

    # ── Diagnóstico pre-merge: comparar nombres de municipios ──
    nombres_bsi    = set(df_bsi_m["municipio"].astype(str).str.strip())
    nombres_gpkg   = set(df_gpkg["municipio"].astype(str).str.strip()) if len(df_gpkg) else set()
    nombres_conapo = set(df_conapo["municipio"].astype(str).str.strip()) if len(df_conapo) else set()

    print(f"  BSI:    {len(nombres_bsi)} municipios → {sorted(nombres_bsi)[:3]}…")
    print(f"  GPKG:   {len(nombres_gpkg)} municipios → {sorted(nombres_gpkg)[:3]}…")
    print(f"  CONAPO: {len(nombres_conapo)} municipios → {sorted(nombres_conapo)[:3]}…")

    coinciden_gpkg   = nombres_bsi & nombres_gpkg
    coinciden_conapo = nombres_bsi & nombres_conapo
    print(f"  Coinciden BSI∩GPKG:   {len(coinciden_gpkg)}/{len(nombres_bsi)}")
    print(f"  Coinciden BSI∩CONAPO: {len(coinciden_conapo)}/{len(nombres_bsi)}")

    if len(coinciden_gpkg) < len(nombres_bsi):
        sin_match_g = sorted(nombres_bsi - nombres_gpkg)
        print(f"  [AVISO] Sin match con GPKG: {sin_match_g[:5]}{'…' if len(sin_match_g)>5 else ''}")
        if nombres_gpkg:
            print(f"          Muestra GPKG:       {sorted(nombres_gpkg)[:5]}")

    # ── Normalización de nombres antes del merge ──
    # Quita acentos, espacios extras y mayúsculas para hacer match robusto
    import unicodedata
    def _norm(s):
        s = str(s).strip()
        s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode("ascii")
        return s.lower()

    df_bsi_m["_key"]  = df_bsi_m["municipio"].map(_norm)
    df_gpkg["_key"]   = df_gpkg["municipio"].map(_norm)
    df_conapo["_key"] = df_conapo["municipio"].map(_norm)

    # Drop la columna municipio de gpkg/conapo para que prevalezca la de BSI
    df_gpkg   = df_gpkg.drop(columns=["municipio"])
    df_conapo = df_conapo.drop(columns=["municipio"])

    df = (df_bsi_m
          .merge(df_gpkg,   on="_key", how="left")
          .merge(df_conapo, on="_key", how="left"))
    df = df.drop(columns=["_key"])

    sin_gpkg   = df["DEN_POB"].isna().sum()  if "DEN_POB"  in df.columns else len(df)
    sin_conapo = df["IMN_2020"].isna().sum() if "IMN_2020" in df.columns else len(df)
    if sin_gpkg > 0:
        print(f"  [AVISO] {sin_gpkg} municipios sin densidad después del merge")
    if sin_conapo > 0:
        print(f"  [AVISO] {sin_conapo} municipios sin CONAPO después del merge")
    df = df.fillna(0)

    # ── DIAGNÓSTICO: imprime valores crudos antes de normalizar ──────────────
    print("\n── Diagnóstico de variables de Exposición (valores crudos) ──")
    cols_exp = [c for c in ["DEN_POB","DEN_VIV","DEN_BRUT"] if c in df.columns]
    if cols_exp:
        diag = df[["municipio"] + cols_exp].copy()
        with pd.option_context("display.float_format", "{:,.4f}".format,
                               "display.max_columns", None,
                               "display.width", 120):
            print(diag.to_string(index=False))
        print()
        for c in cols_exp:
            vals = df[c]
            print(f"  {c:<12} min={vals.min():>10.4f}  max={vals.max():>10.4f}"
                  f"  mean={vals.mean():>10.4f}  nunique={vals.nunique()}")
        print()
    else:
        print("  [AVISO] Ninguna columna de densidad presente en el DataFrame.")

    print("── Diagnóstico de variables de Peligro (valores crudos) ──")
    cols_pel = [c for c in ["IDN","ISP","SD25","DELTA_VEG"] if c in df.columns]
    for c in cols_pel:
        vals = df[c]
        print(f"  {c:<12} min={vals.min():>10.4f}  max={vals.max():>10.4f}"
              f"  mean={vals.mean():>10.4f}  nunique={vals.nunique()}")

    print("\n── Diagnóstico de variables de Vulnerabilidad (valores crudos) ──")
    cols_vul = [c for c in ["IMN_2020","PO2SM","ANALF","SBASC"] if c in df.columns]
    for c in cols_vul:
        vals = df[c]
        print(f"  {c:<12} min={vals.min():>10.4f}  max={vals.max():>10.4f}"
              f"  mean={vals.mean():>10.4f}  nunique={vals.nunique()}")
    print()
    # ─────────────────────────────────────────────────────────────────────────

    # 4. Calcular componentes
    print("[►] Calculando componentes P, E, V...")

    df["P"] = componente_ponderada(df, W_P)
    df["E"] = componente_ponderada(df, W_E)
    df["V"] = componente_ponderada(df, W_V)

    # Diagnóstico post-normalización
    print("\n── Componentes calculadas (post-normalización) ──")
    for comp in ["P","E","V"]:
        vals = df[comp]
        print(f"  {comp}  min={vals.min():.4f}  max={vals.max():.4f}"
              f"  mean={vals.mean():.4f}  nunique={vals.nunique()}")
    print()

    # 5. Calcular IR  (producto geométrico ponderado)
    # IR = P^W_P × E^W_E × V^W_V
    # Para evitar IR=0 cuando una componente es exactamente 0 usamos +ε
    EPS = 1e-6
    df["IR"] = (
        (df["P"] + EPS) ** W_PELIGRO *
        (df["E"] + EPS) ** W_EXPOSICION *
        (df["V"] + EPS) ** W_VULNERABILIDAD
    )
    # Renormalizar al rango [0,1]
    df["IR"] = normalizar_minmax(df["IR"])
    df["clasificacion"] = df["IR"].map(clasificar_ir)
    df = df.sort_values("IR", ascending=False).reset_index(drop=True)

    # 6. Exportar Excel completo
    cols_export = [
        "municipio", "IR", "clasificacion", "P", "E", "V",
        "IDN", "ISP", "SD17", "SD25", "DELTA_VEG", "VEL_CAMBIO",
        "DEN_POB", "DEN_VIV", "DEN_BRUT",
        "IMN_2020", "PO2SM", "ANALF", "SBASC",
    ]
    cols_export = [c for c in cols_export if c in df.columns]
    ruta_xlsx = os.path.join(OUTPUT_DIR, "indice_riesgo_municipios.xlsx")
    df[cols_export].to_excel(ruta_xlsx, index=False)
    print(f"  [OK] Excel → '{ruta_xlsx}'")

    # 7. Resumen consola
    print(f"\n── Clasificación de municipios ──")
    for cls, grp in df.groupby("clasificacion"):
        muns = ", ".join(grp["municipio"].head(3))
        extra = f" (+{len(grp)-3} más)" if len(grp) > 3 else ""
        print(f"  {cls:<12} ({len(grp):>2} municipios) · {muns}{extra}")

    print(f"\n── Top 10 por IR ──")
    cols_show = ["municipio","IR","clasificacion","P","E","V"]
    with pd.option_context("display.float_format", "{:.3f}".format,
                           "display.max_columns", None, "display.width", 110):
        print(df[[c for c in cols_show if c in df.columns]].head(10).to_string(index=False))

    # 8. Gráficas
    print(f"\n── Generando gráficas ──")
    archivos = [ruta_xlsx]
    archivos.append(graficar_ranking(df))
    archivos.append(graficar_scatter(df))

    # 9. Actualizar JSON dashboard
    print(f"\n── Actualizando dashboard JSON ──")
    archivos.append(exportar_json(df))

    print(f"\n{'─'*55}")
    print("[✓] Proceso completado.")
    print(f"    Carpeta: {OUTPUT_DIR}")
    for f in archivos:
        if f: print(f"    · {os.path.basename(f)}")
    print()


if __name__ == "__main__":
    main()