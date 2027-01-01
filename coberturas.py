"""Liquidación horaria de las coberturas mensuales de Coberpower."""

import pandas as pd

from apuestas import entrega_mensual_a_fecha


ZONA_ENTREGA = 'Europe/Madrid'


def spot_publicado_del_mes(spot_horario, entrega, ahora):
    inicio = entrega_mensual_a_fecha(entrega).tz_localize(ZONA_ENTREGA)
    fin = inicio + pd.DateOffset(months=1)
    spot = (
        spot_horario.loc[spot_horario['hora'].ge(inicio) & spot_horario['hora'].lt(fin)]
        .set_index('hora')['omie'].dropna().sort_index()
    )
    ultimo_dia = ahora if spot.empty else max(ahora, spot.index[-1])
    fin_del_dia = ultimo_dia.tz_convert(ZONA_ENTREGA).normalize() + pd.DateOffset(days=1)
    corte = max(inicio, min(fin, fin_del_dia))
    horas_periodo = int((corte - inicio) / pd.Timedelta(hours=1))
    return spot, horas_periodo, ahora >= fin


def calcular_ranking_minicober(spot, cierres, participantes, entrega):
    """Liquida 1 MWh por hora disponible para cada participante elegible."""
    mes = entrega_mensual_a_fecha(entrega)
    mes_elegible = pd.to_datetime(participantes['primer_mes_elegible'].map(entrega_mensual_a_fecha))
    estado = participantes['estado'].astype('string').str.strip().str.upper().replace('', pd.NA)
    registrados = participantes['nombre'].astype('string').str.strip()
    elegibles = registrados.loc[estado.eq('ACTIVO') & mes_elegible.le(mes)]
    registro_definido = estado.notna() & (estado.ne('ACTIVO') | mes_elegible.notna())

    columnas_cierres = ['nombre', 'entrega', 'fecha_operacion', 'porcentaje_cubierto', 'precio_cierre']
    if cierres.empty:
        cierres = cierres.reindex(columns=columnas_cierres)
    elif not set(columnas_cierres).issubset(cierres):
        raise ValueError('Faltan columnas en la hoja de cierres.')
    cierres = cierres.loc[cierres['entrega'].eq(entrega), columnas_cierres].copy()
    cierres['nombre'] = cierres['nombre'].astype('string').str.strip()
    nombres = pd.concat([
        elegibles, cierres.loc[~cierres['nombre'].isin(registrados.loc[registro_definido]), 'nombre'],
    ]).dropna()
    nombres = nombres.loc[nombres.ne('')].drop_duplicates()
    cierres['porcentaje_cubierto'] = pd.to_numeric(cierres['porcentaje_cubierto'], errors='coerce')
    cierres = cierres.loc[cierres['porcentaje_cubierto'].ne(0)]
    cierres['precio_cierre'] = pd.to_numeric(cierres['precio_cierre'], errors='coerce')
    cierres['hora_efectiva'] = (
        pd.to_datetime(cierres['fecha_operacion'], format='mixed', errors='coerce')
        .dt.tz_localize(ZONA_ENTREGA, ambiguous='NaT', nonexistent='NaT')
        .dt.tz_convert('UTC').dt.ceil('h')
    )
    por_participante = {nombre: grupo for nombre, grupo in cierres.groupby('nombre')}

    filas = []
    for nombre in nombres:
        operaciones = por_participante.get(nombre, cierres.iloc[0:0])
        porcentajes = operaciones['porcentaje_cubierto']
        datos_incompletos = operaciones[
            ['hora_efectiva', 'porcentaje_cubierto', 'precio_cierre']
        ].isna().any().any()
        if datos_incompletos or porcentajes.lt(0).any() or porcentajes.sum() > 100:
            filas.append({'nombre': nombre, 'coste_total': float('nan')})
            continue

        cubierto = pd.Series(0.0, index=spot.index)
        coste = spot.copy()
        for operacion in operaciones.itertuples(index=False):
            horas_cubiertas = spot.index >= operacion.hora_efectiva
            fraccion = operacion.porcentaje_cubierto / 100
            cubierto.loc[horas_cubiertas] += fraccion
            coste.loc[horas_cubiertas] += fraccion * (operacion.precio_cierre - spot.loc[horas_cubiertas])

        cobertura_media = cubierto.mean() * 100
        filas.append({
            'nombre': nombre,
            'cubierto': cobertura_media,
            'mercado': 100 - cobertura_media,
            'coste_medio': coste.mean(),
            'coste_total': coste.sum(),
        })

    columnas = ['nombre', 'cubierto', 'mercado', 'coste_medio', 'coste_total']
    ranking = pd.DataFrame(filas, columns=columnas).sort_values(['coste_total', 'nombre'])
    costes = pd.to_numeric(ranking['coste_total'])
    ranking.insert(0, 'posicion', costes.round(2).rank(method='min').astype('Int64'))
    return ranking
