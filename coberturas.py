"""Liquidación horaria de las coberturas mensuales de Coberpower."""

from dataclasses import dataclass

import pandas as pd
import plotly.graph_objects as go

from apuestas import entrega_mensual_a_fecha


ZONA_ENTREGA = 'Europe/Madrid'


@dataclass
class DetalleMinicober:
    horario: pd.DataFrame
    cierres_aplicados: pd.DataFrame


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


def liquidar_minicober(spot, cierres, participantes, entrega):
    """Calcula el ranking y el ahorro horario usando la misma liquidación de 1 MWh por hora."""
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
    detalle_por_participante = {}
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
        if cubierto.gt(0).any():
            coste_cubierto = coste - spot * (1 - cubierto)
            detalle_horario = pd.DataFrame({
                'spot': spot,
                'precio_cobertura': coste_cubierto / cubierto.where(cubierto.gt(0)),
                'ahorro': spot - coste,
            })
            detalle_por_participante[nombre] = DetalleMinicober(
                horario=detalle_horario,
                cierres_aplicados=operaciones.loc[operaciones['hora_efectiva'].le(spot.index[-1])],
            )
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
    return ranking, detalle_por_participante


def calcular_ranking_minicober(spot, cierres, participantes, entrega):
    ranking, _ = liquidar_minicober(spot, cierres, participantes, entrega)
    return ranking


def etiquetas_horarias(horas):
    ambiguas = horas.tz_localize(None).duplicated(keep=False)
    etiquetas = pd.Series(horas.strftime('%d/%m/%Y %H:%M'), index=horas)
    etiquetas.loc[ambiguas] = horas[ambiguas].strftime('%d/%m/%Y %H:%M %Z')
    return etiquetas


def graficar_ahorro_minicober(detalle_horario, entrega):
    inicio = entrega_mensual_a_fecha(entrega).tz_localize(ZONA_ENTREGA)
    fin = inicio + pd.DateOffset(months=1)
    horas_mes = pd.date_range(inicio, fin, freq='h', inclusive='left')
    dias = list(range(1, inicio.days_in_month + 1))
    horas_locales = horas_mes.tz_localize(None)
    horas_repetidas = horas_locales.duplicated()
    datos = detalle_horario.reindex(horas_mes).assign(
        dia=horas_mes.day,
        periodo_horario=horas_mes.hour + 1,
        instante=etiquetas_horarias(horas_mes),
    )
    datos['hora'] = datos['periodo_horario'].astype(str)
    datos.loc[horas_repetidas, 'hora'] += ' (2.ª)'
    separadores_es = str.maketrans(',.', '.,')

    def formatear_precio(valor):
        return f'{valor:,.2f}'.translate(separadores_es) + ' €/MWh'

    precios_spot = datos['spot'].map(formatear_precio, na_action='ignore')
    precios_cobertura = datos['precio_cobertura'].map(formatear_precio, na_action='ignore')
    diferenciales = datos['ahorro'].map(
        lambda valor: f'{valor:+,.2f}'.translate(separadores_es), na_action='ignore',
    )
    datos['detalle'] = (
        '<b>' + datos['instante'] + '</b><br>Precio spot: ' + precios_spot
        + '<br>Precio medio cobertura: ' + precios_cobertura.fillna('—')
        + '<br>Ahorro frente a OMIE: ' + diferenciales + ' €'
    )
    horas = datos.sort_values('periodo_horario', kind='stable')['hora'].unique().tolist()
    matriz_ahorro = datos.pivot(index='hora', columns='dia', values='ahorro').reindex(
        index=horas, columns=dias,
    )
    matriz_detalle = datos.pivot(index='hora', columns='dia', values='detalle').reindex(
        index=horas, columns=dias,
    )
    limite = max(0.01, datos['ahorro'].abs().max())
    figura = go.Figure(go.Heatmap(
        x=dias,
        y=horas,
        z=matriz_ahorro.to_numpy(),
        customdata=matriz_detalle.to_numpy(),
        zmin=-limite,
        zmax=limite,
        colorscale=[[0, '#dc2626'], [0.5, '#394352'], [1, '#22c55e']],
        colorbar=dict(title='Ahorro (€)', tickformat='+.2f'),
        xgap=2,
        ygap=2,
        hoverongaps=False,
        hovertemplate='%{customdata}<extra></extra>',
    ))
    figura.update_layout(
        height=550,
        margin=dict(l=55, r=15, t=15, b=55),
        separators=',.',
        hoverlabel=dict(font=dict(size=18)),
        xaxis=dict(title='Día del mes de entrega', tickmode='array', tickvals=dias),
        yaxis=dict(
            title='Hora peninsular', type='category', autorange='reversed',
            categoryorder='array', categoryarray=horas, tickmode='array', tickvals=horas,
        ),
    )
    return figura


def graficar_spot_minicober(spot, cierres_aplicados=None):
    horas_locales = spot.index.tz_convert(ZONA_ENTREGA)
    # Plotly recibe instantes UTC para que las dos horas del cambio de otoño sean distintas.
    horas_utc = spot.index.tz_convert('UTC').tz_localize(None)
    figura = go.Figure(go.Bar(
        x=horas_utc + pd.Timedelta(minutes=30),
        y=spot.to_numpy(),
        width=55 * 60 * 1000,
        name='Spot OMIE',
        marker_color='#3b82f6',
        customdata=etiquetas_horarias(horas_locales).tolist(),
        hovertemplate='<b>%{customdata}</b><br>Precio spot: %{y:,.2f} €/MWh<extra></extra>',
    ))

    if cierres_aplicados is not None:
        inicio = horas_utc[0]
        fin = horas_utc[-1] + pd.Timedelta(hours=1)
        separadores_es = str.maketrans(',.', '.,')
        cierres_ordenados = cierres_aplicados.sort_values('hora_efectiva', kind='stable')
        for cierre in cierres_ordenados.itertuples(index=False):
            inicio_cierre = max(inicio, cierre.hora_efectiva.tz_localize(None))
            porcentaje = f'{cierre.porcentaje_cubierto:,.2f}'.translate(separadores_es)
            precio = f'{cierre.precio_cierre:,.2f}'.translate(separadores_es)
            figura.add_trace(go.Scatter(
                x=[inicio_cierre, fin],
                y=[cierre.precio_cierre, cierre.precio_cierre],
                mode='lines',
                name=f'{porcentaje} % · {precio} €/MWh',
                line=dict(width=3, dash='dash'),
                hoverinfo='skip',
            ))

    dias = horas_locales.normalize().unique()
    dias_eje = dias[::(len(dias) + 9) // 10]
    figura.update_layout(
        title='Spot horario y coberturas',
        height=430,
        margin=dict(l=60, r=15, t=55, b=55),
        separators=',.',
        hoverlabel=dict(font=dict(size=18)),
        showlegend=True,
        legend=dict(orientation='h', yanchor='top', y=-0.18),
        xaxis=dict(
            title='Día de entrega',
            tickmode='array',
            tickvals=dias_eje.tz_convert('UTC').tz_localize(None),
            ticktext=dias_eje.strftime('%d/%m'),
        ),
        yaxis=dict(title='Precio (€/MWh)'),
    )
    return figura
