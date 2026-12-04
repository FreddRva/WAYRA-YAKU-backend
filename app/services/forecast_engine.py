from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone
from typing import Any

import numpy as np
import pandas as pd
from sqlalchemy.orm import Session

from app.database.models import TelemetryRecord

MESES_ES = [
    "", "Enero", "Febrero", "Marzo", "Abril", "Mayo", "Junio",
    "Julio", "Agosto", "Septiembre", "Octubre", "Noviembre", "Diciembre",
]
DIAS_ES = ["Lun", "Mar", "Mié", "Jue", "Vie", "Sáb", "Dom"]


def _clamp(val: float, lo: float, hi: float) -> float:
    return float(max(lo, min(hi, val)))


class HistoricalForecastEngine:
    """
    Motor predictivo multidiario y estacional para Wayra Yaku (Cachi-Apacheta).
    Combina:
      1. Climatología horaria real de 2 años en `history.csv` (2024-01-01 .. 2025-12-31, 17,544 filas)
         para caracterizar el régimen por mes y día del año (heladas, lluvias, turbidez cruda).
      2. Serie reciente en PostgreSQL (`telemetry_logs`, últimos 14 días) para ajustar el nivel
         actual de filtración (turbidez, pH, TDS, caudal) y las tendencias reales de los últimos días.
    """

    def __init__(self) -> None:
        self._monthly_stats: dict[int, dict[str, float]] = {}
        self._doy_stats: dict[int, dict[str, float]] = {}
        self._loaded = False
        self._load_historical_baseline()

    def _csv_path(self) -> str:
        # Busca history.csv en la raíz de ai-service (dos niveles arriba de app/services)
        base_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
        candidate = os.path.join(base_dir, "history.csv")
        if os.path.exists(candidate):
            return candidate
        return "history.csv"

    def _load_historical_baseline(self) -> None:
        path = self._csv_path()
        if not os.path.exists(path):
            return
        try:
            df = pd.read_csv(path)
            n = len(df)
            if n < 24 * 30:
                return

            # history.csv fue descargado de Open-Meteo horario desde 2024-01-01 00:00
            dt_index = pd.date_range(start="2024-01-01 00:00:00", periods=n, freq="h")
            df["dt"] = dt_index
            df["month"] = dt_index.month
            df["doy"] = dt_index.dayofyear
            df["date"] = dt_index.date

            # Agregado diario del histórico real de Cachi-Apacheta (12 variables)
            daily = df.groupby("date").agg(
                month=("month", "first"),
                doy=("doy", "first"),
                temp_min=("temperatura", "min"),
                temp_max=("temperatura", "max"),
                temp_mean=("temperatura", "mean"),
                hum_mean=("humedad", "mean"),
                pres_mean=("presion", "mean"),
                lluvia_max=("aguaAnalogico", "max"),
                turb_mean=("turbidez", "mean"),
                tds_mean=("tds", "mean"),
                ph_mean=("ph", "mean"),
                caudal_mean=("caudal", "mean"),
                aire_max=("aire", "max"),
                sed_mean=("sedimento", "mean"),
                temp_liq_min=("temp_liquido", "min"),
            ).reset_index(drop=True)

            # En history.csv, aguaAnalogico >= 220 indica precipitación horaria real (> 0.4 mm/h)
            # y temp_min <= 0.0 °C corresponde a helada real (punto de congelación)
            daily["es_lluvia"] = (daily["lluvia_max"] >= 220).astype(float)
            daily["es_helada"] = (daily["temp_min"] <= 0.0).astype(float)

            for m in range(1, 13):
                sub = daily[daily["month"] == m]
                if sub.empty:
                    continue
                self._monthly_stats[m] = {
                    "temp_min_prom": round(float(sub["temp_min"].mean()), 1),
                    "temp_max_prom": round(float(sub["temp_max"].mean()), 1),
                    "noches_helada_pct": round(float(sub["es_helada"].mean() * 100.0), 0),
                    "dias_lluvia_pct": round(float(sub["es_lluvia"].mean() * 100.0), 0),
                    "turbidez_cruda_prom": round(float(sub["turb_mean"].mean()), 1),
                    "humedad_prom": round(float(sub["hum_mean"].mean()), 0),
                }

            # Estadística suavizada por día del año (±5 días) para proyecciones diarias finas
            for d in range(1, 367):
                dist = np.minimum(np.abs(daily["doy"] - d), 366 - np.abs(daily["doy"] - d))
                sub = daily[dist <= 5]
                if sub.empty:
                    continue
                self._doy_stats[d] = {
                    "temp_min": float(sub["temp_min"].mean()),
                    "temp_max": float(sub["temp_max"].mean()),
                    "prob_lluvia": float(sub["es_lluvia"].mean() * 100.0),
                    "prob_helada": float(sub["es_helada"].mean() * 100.0),
                    "turb_cruda": float(sub["turb_mean"].mean()),
                    "aire_max": float(sub["aire_max"].mean()),
                    "sed_mean": float(sub["sed_mean"].mean()),
                    "temp_liq_min": float(sub["temp_liq_min"].mean()),
                }

            self._loaded = True
        except Exception as exc:
            print(f"[forecast] No se pudo cargar climatología histórica: {exc}")

    def _mes_stats(self, mes: int) -> dict[str, Any]:
        st = self._monthly_stats.get(mes, {
            "temp_min_prom": 3.5,
            "temp_max_prom": 15.0,
            "noches_helada_pct": 20.0,
            "dias_lluvia_pct": 35.0,
            "turbidez_cruda_prom": 12.0,
            "humedad_prom": 70.0,
        })
        if st["noches_helada_pct"] >= 45 and st["dias_lluvia_pct"] < 50:
            regimen = "Temporada de heladas"
        elif st["dias_lluvia_pct"] >= 65:
            regimen = "Temporada de lluvias"
        elif st["noches_helada_pct"] >= 25:
            regimen = "Transición fría"
        else:
            regimen = "Régimen moderado"
        return {
            "mes_num": mes,
            "mes_nombre": MESES_ES[mes],
            "regimen": regimen,
            **st,
        }

    def generate_forecast(self, db: Session) -> dict[str, Any]:
        # Hora local de Perú (UTC-5) para fechas y días de la semana coherentes con el usuario
        tz_pe = timezone(timedelta(hours=-5))
        ahora = datetime.now(tz_pe)
        mes_actual = ahora.month
        mes_anterior = 12 if mes_actual == 1 else mes_actual - 1
        mes_siguiente = 1 if mes_actual == 12 else mes_actual + 1

        # 1. Consultar hasta 14 días recientes de la base de datos PostgreSQL
        desde_14d = datetime.now(timezone.utc) - timedelta(days=14)
        rows = (
            db.query(TelemetryRecord)
            .filter(TelemetryRecord.timestamp >= desde_14d)
            .order_by(TelemetryRecord.timestamp.asc())
            .all()
        )
        if not rows:
            # Fallback a los últimos 200 registros disponibles sin filtro temporal
            rows = list(
                reversed(
                    db.query(TelemetryRecord)
                    .order_by(TelemetryRecord.timestamp.desc())
                    .limit(200)
                    .all()
                )
            )

        # Agrupar lecturas reales por fecha local
        by_day: dict[str, list[TelemetryRecord]] = {}
        for r in rows:
            ts = r.timestamp
            if ts is None:
                continue
            if ts.tzinfo is None:
                ts = ts.replace(tzinfo=timezone.utc)
            key = ts.astimezone(tz_pe).strftime("%Y-%m-%d")
            by_day.setdefault(key, []).append(r)

        dias_bd = sorted(by_day.keys())
        dias_analizados = len(dias_bd)
        total_muestras = len(rows)

        # Estadísticas actuales (último día / últimas lecturas)
        recientes = rows[-60:] if rows else []
        if recientes:
            temp_act = float(np.mean([r.temperatura for r in recientes]))
            hum_act = float(np.mean([r.humedad for r in recientes]))
            pres_act = float(np.mean([r.presion for r in recientes]))
            lluvia_act = float(np.mean([r.aguaAnalogico for r in recientes]))
            suelo_act = float(np.mean([r.suelo for r in recientes]))
            turb_act = float(np.mean([r.turbidez for r in recientes]))
            ph_act = float(np.mean([r.ph for r in recientes]))
            tds_act = float(np.mean([r.tds for r in recientes]))
            caudal_act = float(np.mean([r.caudal for r in recientes]))
            temp_liq_act = float(np.mean([r.temp_liquido for r in recientes]))
            uv_act = float(np.mean([r.aire for r in recientes]))
            sed_act = float(np.mean([r.sedimento for r in recientes]))
            anomalias_recientes = sum(1 for r in rows[-200:] if r.is_anomaly)
        else:
            temp_act, hum_act, pres_act = 14.0, 65.0, 732.0
            lluvia_act, suelo_act = 1500.0, 2100.0
            turb_act, ph_act, tds_act, caudal_act, temp_liq_act = 2.2, 7.15, 150.0, 17.8, 14.0
            uv_act, sed_act = 520.0, 7.0
            anomalias_recientes = 0

        # Pendientes inter-diarias reales si hay >= 2 días en BD
        tend_temp_dia = 0.0
        tend_turb_dia = 0.0
        tend_caudal_dia = 0.0
        tend_pres_dia = 0.0

        if dias_analizados >= 2:
            xs = np.arange(dias_analizados, dtype=float)
            temp_d = np.array([np.mean([r.temperatura for r in by_day[d]]) for d in dias_bd])
            turb_d = np.array([np.mean([r.turbidez for r in by_day[d]]) for d in dias_bd])
            caud_d = np.array([np.mean([r.caudal for r in by_day[d]]) for d in dias_bd])
            pres_d = np.array([np.mean([r.presion for r in by_day[d]]) for d in dias_bd])

            def _slope(arr: np.ndarray, cap: float) -> float:
                if len(arr) < 2:
                    return 0.0
                m = float(np.polyfit(xs, arr, 1)[0])
                return _clamp(m, -cap, cap)

            tend_temp_dia = _slope(temp_d, 1.2)
            tend_turb_dia = _slope(turb_d, 1.5)
            tend_caudal_dia = _slope(caud_d, 0.8)
            tend_pres_dia = _slope(pres_d, 1.5)

        # 2. Comparativa estacional (Mes Anterior vs Actual vs Próximo) desde history.csv
        est_ant = self._mes_stats(mes_anterior)
        est_act = self._mes_stats(mes_actual)
        est_sig = self._mes_stats(mes_siguiente)

        # Calibración entre la estación instalada y el promedio histórico del mes actual
        hist_doy_hoy = self._doy_stats.get(ahora.timetuple().tm_yday, {
            "temp_min": est_act["temp_min_prom"],
            "temp_max": est_act["temp_max_prom"],
            "prob_lluvia": est_act["dias_lluvia_pct"],
            "prob_helada": est_act["noches_helada_pct"],
            "turb_cruda": est_act["turbidez_cruda_prom"],
        })
        hist_temp_medio = (hist_doy_hoy["temp_min"] + hist_doy_hoy["temp_max"]) / 2.0
        offset_temp = _clamp(temp_act - hist_temp_medio, -4.0, 6.0)

        # Señales inmediatas de lluvia para mañana (humedad + lluvia actual + caída barométrica + suelo)
        bonus_lluvia_hoy = 0.0
        if lluvia_act > 2500:
            bonus_lluvia_hoy += 30.0
        elif lluvia_act > 1900:
            bonus_lluvia_hoy += 10.0
        if hum_act >= 78:
            bonus_lluvia_hoy += 15.0
        elif hum_act <= 48:
            bonus_lluvia_hoy -= 15.0
        if suelo_act >= 2700:
            bonus_lluvia_hoy += 8.0
        if tend_pres_dia <= -0.6:
            bonus_lluvia_hoy += 14.0

        # 3. Proyección diaria de los próximos 7 días (clima + filtración de agua)
        pronostico_dias: list[dict[str, Any]] = []
        for offset in range(1, 8):
            fecha_d = ahora + timedelta(days=offset)
            doy = fecha_d.timetuple().tm_yday
            h_d = self._doy_stats.get(doy, hist_doy_hoy)

            # El peso de los sensores actuales decae gradualmente del día 1 al día 7 hacia el patrón estacional
            peso_actual = max(0.25, 1.0 - (offset - 1) * 0.12)
            t_min = round(h_d["temp_min"] + offset_temp * peso_actual * 0.6 + tend_temp_dia * min(offset, 3) * 0.35, 1)
            t_max = round(max(t_min + 4.5, h_d["temp_max"] + offset_temp * peso_actual * 0.6 + tend_temp_dia * min(offset, 3) * 0.35), 1)

            prob_lluvia = round(_clamp(h_d["prob_lluvia"] + bonus_lluvia_hoy * peso_actual, 5.0, 95.0))
            prob_helada = round(_clamp(
                h_d["prob_helada"] + (25.0 if t_min <= 2.0 else 10.0 if t_min <= 5.0 else -15.0 * peso_actual),
                2.0,
                95.0,
            ))

            # Predicción de Fase 02 (filtración) y Fase 03 (post-filtración y entorno)
            carga_lluvia_ntu = max(0.0, (prob_lluvia - 45.0) / 50.0) * 1.6
            turb_est = round(_clamp(turb_act + tend_turb_dia * min(offset, 4) * 0.35 + carga_lluvia_ntu, 0.8, 18.0), 1)
            ph_est = round(_clamp(ph_act - (0.08 if prob_lluvia >= 65 else 0.0), 6.2, 8.6), 2)
            tds_est = round(_clamp(tds_act + (18.0 if prob_lluvia >= 65 else 0.0), 60.0, 1200.0), 0)
            caudal_est = round(_clamp(caudal_act + tend_caudal_dia * min(offset, 4) * 0.35 + (0.6 if prob_lluvia >= 70 else -0.2 * (offset / 7.0)), 4.0, 26.0), 1)

            temp_agua_est = round(_clamp(temp_liq_act + (t_min - est_act["temp_min_prom"]) * 0.15 - (0.3 if prob_helada >= 35 else 0.0), 1.5, 28.0), 1)
            uv_base = float(h_d.get("aire_max", 1200.0))
            uv_est = round(_clamp(uv_act * peso_actual + uv_base * (1.0 - peso_actual) * (0.75 if prob_lluvia >= 65 else 1.05), 100.0, 3900.0))
            sed_est = round(_clamp(sed_act + (4.5 if prob_lluvia >= 65 else 1.0) * (offset / 7.0), 2.0, 120.0), 1)

            if turb_est > 5.0:
                riesgo_dia = "critico"
                estado_filtro = "Retrolavado requerido"
            elif t_min <= 0.5 or temp_agua_est <= 4.0:
                riesgo_dia = "critico"
                estado_filtro = "Resguardo por helada"
            elif turb_est > 3.6 or prob_lluvia >= 65:
                riesgo_dia = "preventivo"
                estado_filtro = "Carga por lluvia"
            elif t_min <= 2.5 or prob_helada >= 35:
                riesgo_dia = "preventivo"
                estado_filtro = "Vigilancia térmica"
            else:
                riesgo_dia = "optimo"
                estado_filtro = "Filtrado estable"

            etiqueta_dia = "Mañana" if offset == 1 else f"{DIAS_ES[fecha_d.weekday()]} {fecha_d.strftime('%d/%m')}"
            pronostico_dias.append({
                "fecha": fecha_d.strftime("%Y-%m-%d"),
                "etiqueta": etiqueta_dia,
                "temp_min": t_min,
                "temp_max": t_max,
                "prob_lluvia": int(prob_lluvia),
                "prob_helada": int(prob_helada),
                "turbidez_est": turb_est,
                "ph_est": ph_est,
                "tds_est": int(tds_est),
                "caudal_est": caudal_est,
                "temp_agua_est": temp_agua_est,
                "uv_est": int(uv_est),
                "sedimento_est": sed_est,
                "riesgo": riesgo_dia,
                "estado_filtro": estado_filtro,
            })

        # 4. Métricas ejecutivas de horizonte multidiario (Mañana, 7 días y Estacional)
        manana = pronostico_dias[0]
        max_turb_7d = max(d["turbidez_est"] for d in pronostico_dias)
        min_temp_7d = min(d["temp_min"] for d in pronostico_dias)
        max_lluvia_72h = max(d["prob_lluvia"] for d in pronostico_dias[:3])
        max_helada_7d = max(d["prob_helada"] for d in pronostico_dias)

        # Días estimados para el próximo retrolavado preventivo de Fase 02
        if turb_act > 5.0 or caudal_act < 11.5:
            dias_retrolavado = 0
        else:
            tasa_carga = max(0.18, (max_turb_7d / 3.5) * 0.45 + max(0.0, tend_turb_dia) * 0.5 + max(0.0, -tend_caudal_dia) * 0.4)
            margen = max(0.5, 5.0 - turb_act)
            dias_retrolavado = int(_clamp(round(margen / tasa_carga), 1, 14))

        # Narrativa estacional comparando mes anterior -> mes actual -> próximo mes
        delta_helada = est_act["noches_helada_pct"] - est_ant["noches_helada_pct"]
        delta_helada_sig = est_sig["noches_helada_pct"] - est_act["noches_helada_pct"]
        delta_lluvia = est_act["dias_lluvia_pct"] - est_ant["dias_lluvia_pct"]

        verbo_helada = "sube hacia" if est_sig["noches_helada_pct"] >= est_act["noches_helada_pct"] else "desciende hacia"
        verbo_lluvia = "sube hacia" if est_sig["dias_lluvia_pct"] >= est_act["dias_lluvia_pct"] else "baja hacia"

        if est_act["noches_helada_pct"] >= 35 and est_act["dias_lluvia_pct"] < 55:
            nivel_estacional = "preventivo" if min_temp_7d > 0.5 else "critico"
            resumen_estacional = (
                f"En {est_ant['mes_nombre']} se registró {int(est_ant['noches_helada_pct'])}% de noches con helada; "
                f"en {est_act['mes_nombre']} el histórico marca {int(est_act['noches_helada_pct'])}% y {verbo_helada} "
                f"{int(est_sig['noches_helada_pct'])}% en {est_sig['mes_nombre']}. Prever protección térmica nocturna en líneas."
            )
        elif est_act["dias_lluvia_pct"] >= 55 or delta_lluvia >= 15:
            nivel_estacional = "preventivo"
            resumen_estacional = (
                f"Tras {est_ant['mes_nombre']} ({int(est_ant['dias_lluvia_pct'])}% días con lluvia, {int(est_ant['noches_helada_pct'])}% helada), "
                f"{est_act['mes_nombre']} registra {int(est_act['dias_lluvia_pct'])}% de frecuencia pluvial y {verbo_lluvia} "
                f"{int(est_sig['dias_lluvia_pct'])}% en {est_sig['mes_nombre']}. Prever mayor arrastre de sedimentos hacia Fase 02."
            )
        else:
            nivel_estacional = "optimo"
            tend_hel = "sin incremento brusco de heladas" if delta_helada <= 10 and delta_helada_sig <= 15 else f"con enfriamiento gradual hacia {est_sig['mes_nombre']}"
            resumen_estacional = (
                f"Tras un {est_ant['mes_nombre']} estable ({int(est_ant['noches_helada_pct'])}% helada / {int(est_ant['dias_lluvia_pct'])}% lluvia), "
                f"{est_act['mes_nombre']} mantiene comportamiento regular {tend_hel}."
            )

        # Resumen de filtración para los próximos 7 días
        if dias_retrolavado <= 2 or max_turb_7d > 4.5:
            nivel_filtracion = "critico" if max_turb_7d > 5.0 else "preventivo"
            resumen_filtracion = (
                f"La evolución de los últimos {max(1, dias_analizados)} días y la lluvia prevista ({max_lluvia_72h}% en 72 h) "
                f"proyectan turbidez de hasta {max_turb_7d} NTU. Programar retrolavado de Fase 02 en ≤ {max(1, dias_retrolavado)} días."
            )
        elif max_lluvia_72h >= 60:
            nivel_filtracion = "preventivo"
            resumen_filtracion = (
                f"Agua filtrada conforme actualmente ({turb_act:.1f} NTU, pH {ph_act:.2f}), pero con {max_lluvia_72h}% de probabilidad de lluvia "
                f"en 72 h puede subir la carga de sólidos hacia Fase 02. Retrolavado preventivo estimado en ~{dias_retrolavado} días."
            )
        else:
            nivel_filtracion = "optimo"
            resumen_filtracion = (
                f"Se prevé operación estable dentro de norma ECA los próximos 7 días (turbidez estimada ≤ {max_turb_7d} NTU, "
                f"pH ~{manana['ph_est']}, TDS ~{manana['tds_est']} ppm). Próximo retrolavado preventivo estimado en ~{dias_retrolavado} días."
            )

        # Resumen de lluvia y helada (mañana / 72 h)
        nivel_clima_72h = (
            "critico" if min_temp_7d <= 1.5 or max_lluvia_72h >= 80
            else "preventivo" if min_temp_7d <= 5.0 or max_lluvia_72h >= 55
            else "optimo"
        )
        resumen_clima_72h = (
            f"Mañana: {manana['prob_lluvia']}% prob. de lluvia y mínima estimada de {manana['temp_min']} °C "
            f"(máx. {manana['temp_max']} °C). Mínima prevista en 7 días: {min_temp_7d} °C "
            f"(riesgo helada: {'ALTO' if max_helada_7d >= 55 else 'MODERADO' if max_helada_7d >= 30 else 'BAJO'})."
        )

        # Resumen de Fase 03 (Post-Filtración y Entorno a 7 días)
        min_temp_agua_7d = min(d["temp_agua_est"] for d in pronostico_dias)
        max_uv_7d = max(d["uv_est"] for d in pronostico_dias)
        max_sed_7d = max(d["sedimento_est"] for d in pronostico_dias)
        tend_presion_txt = "En descenso (ráfagas)" if tend_pres_dia <= -0.6 else "Estable" if abs(tend_pres_dia) < 0.6 else "En ascenso (calma)"
        nivel_post = (
            "critico" if min_temp_agua_7d <= 4.0 or max_sed_7d > 50
            else "preventivo" if min_temp_agua_7d <= 7.0 or max_uv_7d > 3000 or max_sed_7d > 25 or tend_pres_dia <= -0.6
            else "optimo"
        )
        if nivel_post == "optimo":
            resumen_post = (
                f"Agua tratada estable (~{min_temp_agua_7d} °C mín.), presión {pres_act:.1f} hPa ({tend_presion_txt.lower()}), "
                f"UV máx. {max_uv_7d} ADC y caseta limpia (≤ {max_sed_7d} PPM)."
            )
        else:
            resumen_post = (
                f"Vigilar salida y reservorio: temp. agua mín. {min_temp_agua_7d} °C, UV hasta {max_uv_7d} ADC "
                f"y aire/sedimento hasta {max_sed_7d} PPM ({tend_presion_txt.lower()})."
            )

        return {
            "generado_en": ahora.isoformat(),
            "base_historica": {
                "registros_historicos": 17544 if self._loaded else 0,
                "dias_recientes_bd": dias_analizados,
                "muestras_recientes_bd": total_muestras,
                "anomalias_recientes": anomalias_recientes,
            },
            "filtracion_7d": {
                "nivel": nivel_filtracion,
                "turbidez_actual": round(turb_act, 2),
                "turbidez_max_7d": max_turb_7d,
                "ph_proyectado": manana["ph_est"],
                "tds_proyectado": manana["tds_est"],
                "caudal_actual": round(caudal_act, 1),
                "caudal_proyectado": manana["caudal_est"],
                "dias_para_retrolavado": dias_retrolavado,
                "resumen": resumen_filtracion,
            },
            "clima_72h": {
                "nivel": nivel_clima_72h,
                "prob_lluvia_manana": manana["prob_lluvia"],
                "prob_lluvia_max_72h": max_lluvia_72h,
                "temp_min_manana": manana["temp_min"],
                "temp_max_manana": manana["temp_max"],
                "temp_min_7d": min_temp_7d,
                "prob_helada_max_7d": max_helada_7d,
                "temp_agua_actual": round(temp_liq_act, 1),
                "humedad_actual": round(hum_act, 0),
                "suelo_actual": round(suelo_act, 0),
                "resumen": resumen_clima_72h,
            },
            "post_filtracion_7d": {
                "nivel": nivel_post,
                "temp_agua_min_7d": min_temp_agua_7d,
                "presion_actual": round(pres_act, 1),
                "tendencia_presion": tend_presion_txt,
                "uv_max_7d": max_uv_7d,
                "sedimento_max_7d": max_sed_7d,
                "resumen": resumen_post,
            },
            "estacional": {
                "nivel": nivel_estacional,
                "mes_anterior": est_ant,
                "mes_actual": est_act,
                "mes_siguiente": est_sig,
                "resumen": resumen_estacional,
            },
            "pronostico_dias": pronostico_dias,
        }


forecast_engine = HistoricalForecastEngine()
