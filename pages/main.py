import streamlit as st
import pandas as pd
import plotly.graph_objects as go
import math
from apuestas import (
    autenticar_google_sheets, acceder_google_sheets,
    omie_diario, obtener_omie_diario, 
    filtrar_mes_apuesta, resultados, omie_mes_apuesta, virtual, resultados_mensuales, obtener_clasificacion_porc, 
    grafico_clasificacion, obtener_comparativa, grafico_comparativo, obtener_omie_omip, grafico_omie_omip, obtener_apuestas,
    obtener_omip_mensual, obtener_datos_mes_entrega, obtener_datos_mes_anterior,
    cargar_historicos_omip)
import time
from datetime import datetime
from threading import Lock
#from utils.auth import acceder_google_sheets, autenticar_google_sheets
#from utils.auth import acceder_google_sheets, autenticar_google_sheets
import base64

MAX_CIERRES_MENSUALES = 3

if "cache_cleared" not in st.session_state:
    st.cache_data.clear()  # Limpiar caché al iniciar
    st.session_state.cache_cleared = True  # Evita que se borre en cada interacción

if 'client' not in st.session_state: 
    st.session_state.client = autenticar_google_sheets()


def cargar_cierres():
    spreadsheet_id_cierres = st.secrets['ID_DRIVE_COBERTURAS']
    st.session_state.worksheet_cierres = (
        st.session_state.client.open_by_key(spreadsheet_id_cierres).sheet1
    )
    datos_cierres = st.session_state.worksheet_cierres.get_all_records(
        value_render_option='UNFORMATTED_VALUE'
    )
    st.session_state.df_cierres = pd.DataFrame(datos_cierres)
    if 'precio_cierre' in st.session_state.df_cierres.columns:
        st.session_state.df_cierres['precio_cierre'] = pd.to_numeric(
            st.session_state.df_cierres['precio_cierre'].replace('', pd.NA),
            errors='coerce',
        )
    if not st.session_state.get('formato_precios_cierres_aplicado', False):
        st.session_state.worksheet_cierres.format(
            'E2:E', {'numberFormat': {'type': 'NUMBER', 'pattern': '0.00'}}
        )
        st.session_state.formato_precios_cierres_aplicado = True
    if st.session_state.df_cierres.empty and not list(st.session_state.df_cierres.columns):
        cabeceras = st.session_state.worksheet_cierres.row_values(1)
        st.session_state.df_cierres = pd.DataFrame(columns=cabeceras)


def cierres_del_producto(entrega):
    cierres = st.session_state.df_cierres
    return cierres.loc[
        cierres['nombre'].eq(st.session_state.nombre) & cierres['entrega'].eq(entrega)
    ].copy()


def porcentajes_cerrados(cierres):
    porcentajes = pd.to_numeric(cierres['porcentaje_cubierto'], errors='coerce')
    return porcentajes[porcentajes.gt(0)]


@st.cache_resource
def bloqueo_registro_cierres():
    return Lock()


def crear_aro_cobertura(porcentaje_cubierto):
    porcentaje_cubierto = max(0, min(100, float(porcentaje_cubierto)))
    radio = 18
    circunferencia = 2 * math.pi * radio
    tramo_cubierto = circunferencia * porcentaje_cubierto / 100
    svg = f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 48 48">
        <circle cx="24" cy="24" r="{radio}" fill="none" stroke="#374151" stroke-width="8"/>
        <circle cx="24" cy="24" r="{radio}" fill="none" stroke="#f28e2b" stroke-width="8"
            stroke-dasharray="{tramo_cubierto:.2f} {circunferencia:.2f}"
            transform="rotate(-90 24 24)"/>
        <text x="24" y="28" text-anchor="middle" font-family="sans-serif" font-size="11" fill="#f8fafc">{porcentaje_cubierto:.0f}%</text>
    </svg>'''
    imagen = base64.b64encode(svg.encode('utf-8')).decode('utf-8')
    return f'data:image/svg+xml;base64,{imagen}'


def seleccionar_producto_operar():
    clic = st.session_state.get('gestionar_producto_operar')
    cartera = st.session_state.get('cartera_operar')
    if clic is not None and cartera is not None:
        st.session_state.producto_operar_seleccionado = cartera.iloc[
            clic['row']
        ]['entrega']


def limpiar_producto_operar():
    entrega = st.session_state.pop('producto_operar_seleccionado', None)
    if entrega:
        st.session_state.pop(f'cierre_pendiente_{entrega}', None)


@st.dialog(
    '\u200b',
    width='large',
    on_dismiss=limpiar_producto_operar,
)
def gestionar_producto_operar(entrega, mes_entrega, df_futuros):
    df_cierres_usuario = pd.DataFrame()
    porcentajes = pd.Series(dtype=float)
    cierres_por_sesion = pd.DataFrame(columns=['fecha_cotizacion', 'porcentaje'])
    if st.session_state.nombre != 'Invitad@':
        cargar_cierres()
        df_cierres_usuario = cierres_del_producto(entrega)
        porcentajes = porcentajes_cerrados(df_cierres_usuario)
        if not df_cierres_usuario.empty:
            df_cierres_usuario['fecha_cotizacion'] = pd.to_datetime(
                df_cierres_usuario['fecha_cotizacion'], errors='coerce'
            )
            df_cierres_usuario['porcentaje_cubierto'] = pd.to_numeric(
                df_cierres_usuario['porcentaje_cubierto'], errors='coerce'
            ).fillna(0)
            df_cierres_usuario['precio_cierre'] = pd.to_numeric(
                df_cierres_usuario['precio_cierre'], errors='coerce'
            )
            cierres_por_sesion = (
                df_cierres_usuario.dropna(subset=['fecha_cotizacion'])
                .groupby('fecha_cotizacion', as_index=False)
                .agg(
                    porcentaje=('porcentaje_cubierto', 'sum'),
                    precio_cierre=('precio_cierre', 'last'),
                )
            )
    limite_alcanzado = len(porcentajes) >= MAX_CIERRES_MENSUALES
    accion = 'Visualizar' if limite_alcanzado else 'Gestionar'
    st.markdown(
        f'## {accion} producto <span style="color:#ff9f1c">{entrega.upper()}</span>',
        unsafe_allow_html=True,
    )
    df_omie_vacio = pd.DataFrame(columns=['mes_apuesta', 'omie'])
    graf_cierres, _, _, _, df_futuro_cierre = obtener_datos_mes_entrega(
        df_futuros,
        mes_entrega,
        entrega,
        df_omie_vacio,
    )
    for serie in graf_cierres.data:
        serie.visible = serie.name == 'omip'
    if not cierres_por_sesion.empty:
        graf_cierres.add_trace(
            go.Bar(
                x=cierres_por_sesion['fecha_cotizacion'],
                y=cierres_por_sesion['porcentaje'],
                customdata=cierres_por_sesion['precio_cierre'],
                yaxis='y2',
                name='Cierre (%)',
                marker_color='#00e676',
                width=8 * 60 * 60 * 1000,
                hovertemplate=(
                    'Sesión: %{x|%d.%m.%Y}<br>'
                    'Valor de cierre (€/MWh): %{customdata:.2f}<br>'
                    'Cobertura (%): %{y:.0f}%<extra></extra>'
                ),
            )
        )
    graf_cierres.update_xaxes(rangeslider_visible=False)
    graf_cierres.update_layout(
        font=dict(size=16),
        hoverlabel=dict(font=dict(size=16)),
        legend=dict(
            orientation='h', yanchor='bottom', y=1.02,
            xanchor='center', x=0.5, title_text='', font=dict(size=16),
        ),
    )
    graf_cierres.update_xaxes(tickfont=dict(size=14), title_font=dict(size=16))
    graf_cierres.update_yaxes(tickfont=dict(size=14), title_font=dict(size=16))
    graf_cierres.update_layout(
        yaxis2=dict(
            title='Cierre',
            range=[0, 100],
            ticksuffix='%',
            overlaying='y',
            side='right',
            showgrid=False,
            tickfont=dict(size=14),
            title_font=dict(size=16),
        )
    )

    ultimo_precio = df_futuro_cierre.iloc[-1]['Precio']
    fecha_cotizacion = df_futuro_cierre.iloc[-1]['Fecha']
    st.markdown(
        f'<div style="font-size:18px; color:#b8c5d6">'
        f'Fecha último registro OMIP disponible: '
        f'<strong style="color:#ff9f1c">{fecha_cotizacion.strftime("%d.%m.%Y")}</strong>. '
        f'Último precio: <strong style="color:#38bdf8">{ultimo_precio:.2f}</strong> €/MWh.'
        f'</div>',
        unsafe_allow_html=True,
    )
    usar_escala_completa = st.checkbox(
        'Usar escala Y completa',
        value=False,
        key=f'operar_escala_y_completa_{entrega}',
    )
    if usar_escala_completa:
        graf_cierres.update_yaxes(rangemode='tozero')
    st.plotly_chart(
        graf_cierres,
        width='stretch',
        key=f'grafico_detalle_operar_{entrega}',
    )

    if st.session_state.nombre == 'Invitad@':
        st.info('Regístrate para poder registrar cierres.', icon='ℹ️')
        if st.button('Salir', width='stretch'):
            st.session_state.pop('producto_operar_seleccionado', None)
            st.rerun()
        return

    porcentaje_cerrado = porcentajes.sum()
    porcentaje_disponible = max(0, 100 - porcentaje_cerrado)
    opciones_porcentaje = list(range(10, int(porcentaje_disponible) + 1, 10))

    col_cerrado, col_abierto = st.columns(2)
    col_cerrado.metric('Cerrado', f'{porcentaje_cerrado:.0f}%')
    col_abierto.metric('Abierto', f'{porcentaje_disponible:.0f}%')

    clave_pendiente = f'cierre_pendiente_{entrega}'
    clave_aviso = f'aviso_cierre_{entrega}'
    if aviso := st.session_state.pop(clave_aviso, None):
        st.warning(aviso)
    if limite_alcanzado:
        st.session_state.pop(clave_pendiente, None)
        st.info('Has alcanzado el límite de tres cierres para este mes de entrega.')
    cierre_pendiente = st.session_state.get(clave_pendiente)
    if cierre_pendiente:
        st.warning(
            f'Vas a cerrar el {cierre_pendiente["porcentaje"]}% de {entrega} '
            f'a {cierre_pendiente["precio"]:.2f} €/MWh.'
        )
        col_cancelar, col_confirmar = st.columns(2)
        if col_cancelar.button('Cancelar', width='stretch'):
            st.session_state.pop(clave_pendiente, None)
            st.rerun()
        if col_confirmar.button(
            'Confirmar cierre', type='primary', width='stretch'
        ):
            with bloqueo_registro_cierres():
                cargar_cierres()
                actuales = porcentajes_cerrados(cierres_del_producto(entrega))
                puede_registrar = (
                    len(actuales) < MAX_CIERRES_MENSUALES
                    and cierre_pendiente['porcentaje'] <= 100 - actuales.sum()
                )
                if puede_registrar:
                    st.session_state.worksheet_cierres.append_row([
                        datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
                        st.session_state.nombre,
                        entrega,
                        cierre_pendiente['porcentaje'],
                        round(float(cierre_pendiente['precio']), 2),
                        cierre_pendiente['fecha_cotizacion'].strftime('%Y-%m-%d'),
                    ])
            st.session_state.pop(clave_pendiente, None)
            if puede_registrar:
                st.session_state.pop('producto_operar_seleccionado', None)
            else:
                st.session_state[clave_aviso] = (
                    'La posición ha cambiado. Revisa los cierres que ya están registrados.'
                )
            st.rerun()
    elif opciones_porcentaje or limite_alcanzado:
        porcentaje_cierre = st.selectbox(
            'Porcentaje a cerrar',
            options=opciones_porcentaje,
            index=None if limite_alcanzado else 0,
            format_func=lambda porcentaje: f'{porcentaje}%',
            key=f'cierres_porcentaje_{entrega}',
            disabled=limite_alcanzado,
        )
        texto_registrar = 'Registrar cierre'
        if not limite_alcanzado:
            texto_registrar += f' del {porcentaje_cierre}% a {ultimo_precio:.2f} €/MWh'
        if st.button(
            texto_registrar,
            type='primary',
            width='stretch',
            disabled=limite_alcanzado,
        ):
            st.session_state[clave_pendiente] = {
                'porcentaje': porcentaje_cierre,
                'precio': ultimo_precio,
                'fecha_cotizacion': fecha_cotizacion,
            }
            st.rerun()
    else:
        st.success('Tienes el 100% de este producto cerrado.')

    # Solo tiene sentido dejar constancia de seguir abierto cuando aún no se
    # ha gestionado el producto. Un cierre previo ya registra esa decisión.
    if (
        porcentaje_disponible > 0
        and not cierre_pendiente
        and df_cierres_usuario.empty
    ):
        texto_abierto = (
            'Me mantengo abierto al 100%'
            if porcentaje_disponible == 100
            else f'Me mantengo abierto en el {porcentaje_disponible:.0f}% restante'
        )
        if st.button(texto_abierto, width='stretch'):
            st.session_state.worksheet_cierres.append_row([
                datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
                st.session_state.nombre,
                entrega,
                0,
                '',
                '',
            ])
            st.session_state.pop('producto_operar_seleccionado', None)
            cargar_cierres()
            st.rerun()

    if st.button('Salir', width='stretch'):
        st.session_state.pop(clave_pendiente, None)
        st.session_state.pop('producto_operar_seleccionado', None)
        st.rerun()

if "nombre" not in st.session_state:
    st.switch_page("spo.py")
    st.stop()

st.title(f'¡Hola, :blue[{st.session_state.nombre}]!')

modo_juego = st.segmented_control(
    'Modalidad',
    options=['Coberturas', 'Predicciones'],
    default='Coberturas',
    key='modo_juego',
    label_visibility='collapsed',
)

if modo_juego != 'Coberturas':
    limpiar_producto_operar()

if modo_juego == 'Coberturas':
    st.markdown(
        """
        <style>
        .coberpower-banner {
            align-items: center;
            background: linear-gradient(110deg, #b9470c, #6f2108);
            border-radius: 10px;
            box-sizing: border-box;
            display: flex;
            gap: 18px;
            min-height: 72px;
            padding: 14px 20px;
        }
        .coberpower-brand {
            color: #ffffff;
            font-size: 28px;
            font-weight: 800;
            letter-spacing: -1.4px;
            line-height: 1;
            white-space: nowrap;
        }
        .coberpower-brand span {
            background: linear-gradient(90deg, #28e5f3, #4ab7ff);
            background-clip: text;
            -webkit-background-clip: text;
            color: transparent;
        }
        .coberpower-divider {
            align-self: stretch;
            border-left: 1px solid #6d8aa0;
        }
        .coberpower-copy {
            color: #ffffff;
            flex: 1;
            font-size: 19px;
            line-height: 1.15;
        }
        .coberpower-copy strong {
            color: #29dff4;
            display: block;
            font-size: 16px;
            letter-spacing: 1.5px;
        }
        .coberpower-year {
            color: #33d8f1;
            font-size: 27px;
            font-weight: 800;
        }
        .coberpower-new {
            background: #ffbf2f;
            border-radius: 5px;
            color: #172d42;
            font-size: 13px;
            font-weight: 900;
            letter-spacing: 1px;
            padding: 4px 7px;
            transform: rotate(-7deg);
        }
        @media (max-width: 620px) {
            .coberpower-banner { gap: 12px; padding: 12px; }
            .coberpower-brand { font-size: 22px; }
            .coberpower-copy { font-size: 16px; }
            .coberpower-copy strong { font-size: 12px; }
            .coberpower-new { font-size: 10px; padding: 3px 5px; }
            .coberpower-year { font-size: 22px; }
        }
        </style>
        <div class="coberpower-banner">
            <div class="coberpower-brand"><span>COBER</span>POWER</div>
            <div class="coberpower-divider"></div>
            <div class="coberpower-copy"><strong>¡ESTRENAMOS JUEGO!</strong>¿Cierras o te la juegas?</div>
            <div class="coberpower-new">NEW</div>
            <div class="coberpower-year">2027</div>
        </div>
        """,
        unsafe_allow_html=True,
    )
    tab_futuros, tab_operar, tab_cierres = st.tabs(
        ['Futuros', 'Operar', 'Cierres']
    )

    with tab_futuros:
        st.info(
            'Consulta la evolución de los productos mensuales disponibles para 2027.',
            icon='ℹ️',
        )
        resumen_futuros = st.container()

        df_futuros_2027, indice_entregas, entregas, _ = obtener_omip_mensual()
        entregas_2027 = [entrega for entrega in entregas if entrega.endswith('-27')]

        if not entregas_2027:
            st.warning('No hay futuros mensuales de 2027 disponibles todavía.')
        else:
            entrega_cobertura = st.selectbox(
                'Selecciona el mes de entrega',
                options=entregas_2027,
                key='coberturas_entrega_seleccionada',
            )
            mes_entrega = indice_entregas[entrega_cobertura]
            df_omie_vacio = pd.DataFrame(columns=['mes_apuesta', 'omie'])
            graf_futuros, _, _, _, df_futuro_seleccionado = obtener_datos_mes_entrega(
                df_futuros_2027,
                mes_entrega,
                entrega_cobertura,
                df_omie_vacio,
            )
            for serie in graf_futuros.data:
                serie.visible = serie.name == 'omip'
            graf_futuros.update_xaxes(rangeslider_visible=False)
            graf_futuros.update_layout(
                font=dict(size=16),
                hoverlabel=dict(font=dict(size=16)),
                legend=dict(
                    orientation='h', yanchor='bottom', y=1.02,
                    xanchor='center', x=0.5, title_text='', font=dict(size=16)
                )
            )
            graf_futuros.update_xaxes(tickfont=dict(size=14), title_font=dict(size=16))
            graf_futuros.update_yaxes(tickfont=dict(size=14), title_font=dict(size=16))
            fecha_ultimo_omip = df_futuros_2027['Fecha'].max().strftime('%d.%m.%Y')
            resumen_futuros.markdown(
                f'<div style="font-size:16px; color:#b8c5d6">'
                f'Fecha último registro OMIP disponible: '
                f'<strong style="font-size:18px; color:#ff9f1c">{fecha_ultimo_omip}</strong>.'
                f'</div>',
                unsafe_allow_html=True,
            )
            for entrega_resumen in entregas_2027[:6]:
                historial_entrega = (
                    df_futuros_2027.loc[
                        df_futuros_2027['Entrega'].eq(entrega_resumen),
                        ['Fecha', 'Precio'],
                    ]
                    .sort_values('Fecha')
                    .tail(2)
                )
                ultimo_precio_resumen = historial_entrega.iloc[-1]['Precio']
                if len(historial_entrega) < 2 or historial_entrega.iloc[-2]['Precio'] == 0:
                    variacion_html = (
                        '<span style="color:#ffd740"><strong>— Sin sesión anterior</strong></span>'
                    )
                else:
                    precio_anterior_resumen = historial_entrega.iloc[-2]['Precio']
                    variacion = ultimo_precio_resumen - precio_anterior_resumen
                    variacion_pct = variacion * 100 / precio_anterior_resumen
                    if variacion < 0:
                        color_variacion, simbolo = '#00e676', '▼'
                    elif variacion > 0:
                        color_variacion, simbolo = '#ff5252', '▲'
                    else:
                        color_variacion, simbolo = '#ffd740', '—'
                    signo = '+' if variacion > 0 else ''
                    variacion_html = (
                        f'<span style="color:{color_variacion}"><strong>{simbolo}</strong></span> '
                        f'<span style="color:{color_variacion}"><strong>'
                        f'{signo}{variacion:.2f}</strong></span> €/MWh '
                        f'(<span style="color:{color_variacion}"><strong>'
                        f'{signo}{variacion_pct:.2f}%</strong></span>)'
                    )
                resumen_futuros.markdown(
                    f'<div style="font-size:18px; line-height:1.55">'
                    f'<span style="color:#38bdf8"><strong>{entrega_resumen.upper()}</strong></span>'
                    f' · Último precio: <span style="color:#38bdf8"><strong>'
                    f'{ultimo_precio_resumen:.2f}</strong></span> €/MWh. '
                    f'{variacion_html}</div>',
                    unsafe_allow_html=True,
                )

            usar_escala_completa = st.checkbox(
                'Usar escala Y completa',
                value=False,
                key='coberturas_escala_y_completa',
            )
            if usar_escala_completa:
                graf_futuros.update_yaxes(rangemode='tozero')
            st.plotly_chart(
                graf_futuros,
                width='stretch',
                key='grafico_futuros_coberturas',
            )

    with tab_operar:
        st.info(
            'Aquí puedes gestionar tu cartera por mes de entrega. Pulsa '
            '**Gestionar** para decidir si realizas '
            ':yellow[hasta tres cierres mensuales] '
            'o si te mantienes abierto en la posición restante.',
            icon='ℹ️',
        )
        fecha_cotizacion_operar = st.empty()
        if st.session_state.nombre == 'Invitad@':
            st.warning(
                'Regístrate para poder realizar cierres o confirmar que te mantienes abierto.',
                icon='⚠️',
            )

        df_futuros_2027, indice_entregas, entregas, _ = obtener_omip_mensual()
        entregas_2027 = [entrega for entrega in entregas if entrega.endswith('-27')]
        fecha_cotizacion_operar.markdown(
            f'<div style="font-size:16px; color:#b8c5d6">'
            f'Fecha última cotización OMIP disponible: '
            f'<strong style="font-size:18px; color:#ff9f1c">'
            f'{df_futuros_2027["Fecha"].max().strftime("%d.%m.%Y")}'
            f'</strong> (valores de CIERRE en €/MWh).</div>',
            unsafe_allow_html=True,
        )

        if not entregas_2027:
            st.warning('No hay futuros mensuales de 2027 disponibles todavía.')
        else:
            cierres_validos = True
            df_cierres_usuario = pd.DataFrame()
            if st.session_state.nombre != 'Invitad@':
                cargar_cierres()
                columnas_cierres = [
                    'fecha_operacion', 'nombre', 'entrega', 'porcentaje_cubierto',
                    'precio_cierre', 'fecha_cotizacion',
                ]
                columnas_faltantes = [
                    columna for columna in columnas_cierres
                    if columna not in st.session_state.df_cierres.columns
                ]
                if columnas_faltantes:
                    cierres_validos = False
                    st.error(
                        'La hoja de cierres no tiene las columnas esperadas: '
                        f'{", ".join(columnas_faltantes)}.'
                    )
                else:
                    df_cierres_usuario = st.session_state.df_cierres[
                        st.session_state.df_cierres['nombre'] == st.session_state.nombre
                    ].copy()

            if cierres_validos:
                filas_cartera = []
                for entrega in entregas_2027:
                    mes_entrega = indice_entregas[entrega]
                    precios = df_futuros_2027.loc[
                        (df_futuros_2027['Mes_Entrega'] == mes_entrega)
                        & (df_futuros_2027['Mes_Fecha'] <= mes_entrega),
                        'Precio',
                    ].tolist()
                    if st.session_state.nombre == 'Invitad@':
                        porcentaje_cerrado = 0
                        numero_cierres = 0
                        gestionado = '🔴 NO'
                    else:
                        cierres_mes = df_cierres_usuario.loc[
                            df_cierres_usuario['entrega'].eq(entrega)
                        ]
                        porcentajes = porcentajes_cerrados(cierres_mes)
                        porcentaje_cerrado = porcentajes.sum()
                        numero_cierres = len(porcentajes)
                        gestionado = '🟢 SI' if not cierres_mes.empty else '🔴 NO'
                    filas_cartera.append({
                        'entrega': entrega,
                        'evolucion_omip': precios,
                        'ultimo_omip': precios[-1] if precios else None,
                        'cobertura': crear_aro_cobertura(porcentaje_cerrado),
                        'gestionado': gestionado,
                        'gestionar': (
                            'Visualizar' if numero_cierres >= MAX_CIERRES_MENSUALES
                            else 'Gestionar'
                        ),
                    })

                st.session_state.cartera_operar = pd.DataFrame(filas_cartera)
                st.markdown('<div style="height:12px"></div>', unsafe_allow_html=True)
                st.dataframe(
                    st.session_state.cartera_operar,
                    hide_index=True,
                    width='stretch',
                    height=410,
                    column_config={
                        'entrega': st.column_config.TextColumn(
                            'Mes de entrega', width='small'
                        ),
                        'evolucion_omip': st.column_config.LineChartColumn(
                            'Evolución OMIP'
                        ),
                        'ultimo_omip': st.column_config.NumberColumn(
                            'Valor CIERRE',
                            format='%.2f',
                            width='small',
                        ),
                        'cobertura': st.column_config.ImageColumn(
                            'Cobertura', width='small'
                        ),
                        'gestionado': st.column_config.TextColumn(
                            'Gestionado', width='small'
                        ),
                        'gestionar': st.column_config.ButtonColumn(
                            'Acción',
                            type='primary',
                            width=110,
                            on_click=seleccionar_producto_operar,
                            key='gestionar_producto_operar',
                        ),
                    },
                    row_height=62,
                )

                entrega_seleccionada = st.session_state.get(
                    'producto_operar_seleccionado'
                )
                if entrega_seleccionada in indice_entregas:
                    gestionar_producto_operar(
                        entrega_seleccionada,
                        indice_entregas[entrega_seleccionada],
                        df_futuros_2027,
                    )


    with tab_cierres:
        if st.session_state.nombre == 'Invitad@':
            st.info('Regístrate para consultar tus cierres.', icon='ℹ️')
        else:
            _, _, entregas, _ = obtener_omip_mensual()
            entregas_2027 = [entrega for entrega in entregas if entrega.endswith('-27')]
            cargar_cierres()

            columnas_cierres = [
                'fecha_operacion', 'nombre', 'entrega', 'porcentaje_cubierto',
                'precio_cierre', 'fecha_cotizacion',
            ]
            columnas_faltantes = [
                columna for columna in columnas_cierres
                if columna not in st.session_state.df_cierres.columns
            ]

            if columnas_faltantes:
                st.error(
                    'La hoja de cierres no tiene las columnas esperadas: '
                    f'{", ".join(columnas_faltantes)}.'
                )
            elif not entregas_2027:
                st.info('Todavía no hay meses de entrega disponibles para 2027.')
            else:
                df_cierres_2027_usuario = st.session_state.df_cierres[
                    (st.session_state.df_cierres['nombre'] == st.session_state.nombre)
                    & (st.session_state.df_cierres['entrega'].isin(entregas_2027))
                ].copy()
                porcentajes_cubiertos = (
                    pd.to_numeric(
                        df_cierres_2027_usuario['porcentaje_cubierto'],
                        errors='coerce',
                    ).groupby(df_cierres_2027_usuario['entrega']).sum()
                    .reindex(entregas_2027, fill_value=0).clip(upper=100)
                )
                grafico_cobertura = go.Figure()
                grafico_cobertura.add_trace(go.Bar(
                    name='Cubierta',
                    y=entregas_2027,
                    x=porcentajes_cubiertos,
                    orientation='h',
                    marker_color='#f28e2b',
                    hovertemplate='%{y}: %{x:.0f}% cubierta<extra></extra>',
                ))
                grafico_cobertura.add_trace(go.Bar(
                    name='Abierta',
                    y=entregas_2027,
                    x=100 - porcentajes_cubiertos,
                    orientation='h',
                    marker_color='#64748b',
                    hovertemplate='%{y}: %{x:.0f}% abierta<extra></extra>',
                ))
                grafico_cobertura.update_layout(
                    barmode='stack',
                    height=300,
                    legend=dict(
                        orientation='h', yanchor='bottom', y=1.02,
                        xanchor='center', x=0.5, title_text=''
                    ),
                    margin=dict(t=40, b=20, l=0, r=0),
                    xaxis=dict(range=[0, 100], ticksuffix='%'),
                )
                grafico_cobertura.update_yaxes(autorange='reversed')
                st.plotly_chart(
                    grafico_cobertura,
                    width='stretch',
                    key='grafico_cobertura_mensual',
                )

                entrega_historial = st.selectbox(
                    'Selecciona el mes de entrega',
                    options=['TODOS', *entregas_2027],
                    key='cierres_historial_entrega_seleccionada',
                )
                df_cierres_usuario = st.session_state.df_cierres[
                    st.session_state.df_cierres['nombre'] == st.session_state.nombre
                ].copy()
                if entrega_historial != 'TODOS':
                    df_cierres_usuario = df_cierres_usuario[
                        df_cierres_usuario['entrega'] == entrega_historial
                    ].copy()

                if df_cierres_usuario.empty:
                    st.info('Todavía no has registrado cierres para este mes.')
                else:
                    st.dataframe(
                        df_cierres_usuario[
                                ['fecha_operacion', 'entrega', 'porcentaje_cubierto',
                             'precio_cierre', 'fecha_cotizacion']
                        ],
                        hide_index=True,
                        width='stretch',
                        column_config={
                                'fecha_operacion': st.column_config.TextColumn(
                                    'Fecha de operación'
                                ),
                                'entrega': st.column_config.TextColumn(
                                    'Mes de entrega'
                                ),
                            'porcentaje_cubierto': st.column_config.NumberColumn(
                                'Cerrado', format='%d%%'
                            ),
                            'precio_cierre': st.column_config.NumberColumn(
                                'Precio de cierre', format='%.2f €/MWh'
                            ),
                                'fecha_cotizacion': st.column_config.TextColumn(
                                    'Fecha de cotización'
                                ),
                        },
                    )

    if st.button('Salir'):
        st.session_state.nombre = None
        st.switch_page('spo.py')
    st.stop()
    

def cargar_apuestas():
    spreadsheet_id_apuestas = st.secrets['ID_DRIVE_APUESTAS']
    st.session_state.worksheet_apuestas, st.session_state.df_apuestas = acceder_google_sheets(spreadsheet_id_apuestas)
    return


if 'worksheet_apuestas' not in st.session_state or 'df_apuestas' not in st.session_state:
    cargar_apuestas()

# Obtenemos los históricos de MEFF
if 'df_historicos_omip' not in st.session_state:
    cargar_historicos_omip()



def autoplay_audio(file_path: str):
                
    with open(file_path, "rb") as f:
        data = f.read()
        b64 = base64.b64encode(data).decode()
        md = f"""
            <audio autoplay="true">
            <source src="data:audio/mp3;base64,{b64}" type="audio/mp3">
            </audio>
            """
        st.markdown(
            md,
            unsafe_allow_html=True,
        )

# usado para las predicciones cuando se abre el plazo
def obtener_apuestas_mes(mes_apuesta):
    
    #df con las apuestas del mes_apuesta, usado para comprobar que no se repite ninguna 
    df_mes_apuesta = st.session_state.df_apuestas[st.session_state.df_apuestas['mes_apuesta'] == mes_apuesta]
    #df con todas las apuestas del usuario pero invertidas (la última es la primera), usado para visualización
    df_apuestas_user = st.session_state.df_apuestas[st.session_state.df_apuestas['nombre'] == st.session_state.nombre].iloc[::-1]
    #df usado para borrar en caso de actualizar la apuesta
    df_apuesta_user = st.session_state.df_apuestas[(st.session_state.df_apuestas['mes_apuesta'] == mes_apuesta) & (st.session_state.df_apuestas['nombre'] == st.session_state.nombre)]

    return df_apuesta_user, df_apuestas_user, df_mes_apuesta #, ws, df_apuestas

#df_omie_diario, meses_miniporra = obtener_omie_diario()
df_omie_diario, meses_miniporra = obtener_omie_diario()
meses_miniporra_invertidos = list(reversed(meses_miniporra))
#print(meses_miniporra_invertidos)
df_FTB_mensual, di_mesaño, li_entregas_2425, li_mesaño = obtener_omip_mensual()
valores_omip_last3 = obtener_datos_mes_anterior(df_FTB_mensual)
combo_omip = valores_omip_last3.set_index('Entrega')['Precio'].to_dict()
valores_omip = [combo_omip.get(mes) for mes in meses_miniporra]

print('combo omip')
print(combo_omip)

df_omip = pd.DataFrame({'mes_miniporra' : meses_miniporra,'omip' : valores_omip})


if 'mes_miniporra_select' not in st.session_state:
    st.session_state.mes_miniporra_select = meses_miniporra_invertidos[0]

print(f'Mes miniporra seleccionado: {st.session_state.mes_miniporra_select}')

st.session_state.omip = df_omip.loc[df_omip['mes_miniporra'] == st.session_state.mes_miniporra_select, 'omip'].values[0]
#print (st.session_state.omip)

ultimo_registro_omie, df_omie_mes_apuesta = filtrar_mes_apuesta(df_omie_diario)
#maximo de omie para definir max del ejeY del grafico de omie
omie_max = df_omie_mes_apuesta['omie'].max()

#establecer el último día con registros
if 'dia_seleccion' not in st.session_state:
    st.session_state.dia_seleccion=ultimo_registro_omie.day
if 'resetear' not in st.session_state:
    st.session_state.dia_seleccion=ultimo_registro_omie.day
#inicializamos animacion como false    
if 'animar' not in st.session_state:
    st.session_state.animar=False

#no se gasta de momento---------------------------------
def resetear():
    st.session_state.dia_seleccion=ultimo_registro_omie.day
def animar():
    st.session_state.dia_seleccion=1
    st.session_state.animar=True
    
if st.session_state.animar:
    for dia in range(1,11):
        st.session_state.dia_seleccion = dia
        #st.write(dia)
        
        time.sleep(1)
        st.rerun()    
    else:
        st.session_state.animar=False
#no se gasta de momento---------------------------------        

#pasamos los parámetros del df omie filtrado por el mes de la apuesta y el día seleccionado
#obtenemos el df del ranking del mes y el df de omie pero con todos los dias, para el gráfico omie-omip

#if 'meff' not in st.session_state:
#    st.session_state.meff=False

try:
    df_ranking, df_ranking_styled, virtual_mvp, df_ranking_powerrange, df_omie_total_mes, media_omie = resultados(df_omie_mes_apuesta)
except Exception as e:
    st.error('Error por inactividad. Logeate de nuevo')

num_participantes = len(df_ranking)
#media_omie=round(df_omie_total_mes['omie'].mean(),2)
df_virtual, df_bloque_1, df_bloque_2, df_bloque_3, dias_mes = virtual(df_omie_total_mes, df_ranking)

#dif_omie_omip=round(st.session_state.omip-media_omie_select,2)
#dif_omie_omip_porc=abs(round(dif_omie_omip*100/media_omie_select,2))




# LAYOUT DE LA PÁGINA-----------------------------------------------------------------------------------------------------------------------
if 'error_message' in st.session_state:
    st.error(st.session_state.error_message)
    del st.session_state.error_message  # Limpiar mensaje

#st.warning('¡Plazo abierto para la **#minipower feb-25!** Accede a través de la pestaña "Predicciones" ',icon="⚠️")

tab1, tab2, tab3, tab_payoffs, tab4, tab5, tab6 = st.tabs(['MiniPowerOMIE', 'Power Range', 'SuperPowerOMIE', 'Payoffs', 'Estadísticas', 'OMIP', 'Predicciones'])


#CLASIFICACIÓN MENSUAL, GRÁFICO DE OMIE Y VIRTUALS DEL MES++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++
with tab1:
    # Info general--------------------------------------------------
    st.info('En este apartado se encuentran datos generales del mes seleccionado, la clasificación mensual, la gráfica de los precios medios diarios de OMIE y los #Virtual del mes.',icon="ℹ️")
    with st.container():
        c1,c2,c3,c4,c5=st.columns(5)
        with c1:
            st.selectbox('Mes MiniPower', options = meses_miniporra_invertidos, key = 'mes_miniporra_select')
            #st.metric('Mes apuesta', value=mes_miniporra)
        with c3:
            st.metric('Día ultimo registro', value = ultimo_registro_omie.day)
        with c2:
            st.metric('Núm. participantes', value = num_participantes)    
        with c4:
            st.metric('Media OMIE', value = media_omie)
        with c5:
            if st.session_state.nombre=='Invitad@':
                st.session_state.apuesta_usuario = None
                st.metric('Tu predicción', value='--')
            else:
                try:
                    st.session_state.apuesta_usuario = df_ranking.loc[df_ranking['nombre'] == st.session_state.nombre, 'apuesta'].values[0]
                    st.metric('Tu predicción', value=f'{st.session_state.apuesta_usuario:.2f}')
                except (IndexError, KeyError):
                    st.session_state.apuesta_usuario = None
                    st.metric('Tu predicción', value='--')
            #st.metric('OMIP Last3 M-1', value=st.session_state.omip,delta=dif_omie_omip_porc)

    # Clasificacion minipower -----------------------------------------------------------
    st.subheader(f'Clasificación mensual de la minipower :orange[{st.session_state.mes_miniporra_select}]',divider='rainbow')
    st.markdown(
        f"""
        <p style='font-size:20px; color:gray; display:inline'>Virtual MVP StarPower: </p>
        &nbsp;
        <p style='font-size:36px; font-weight:bold; color:orange; display:inline'> {virtual_mvp}</p>
        """,
        unsafe_allow_html=True
    )
    st.dataframe(df_ranking_styled, hide_index=True, width='stretch')

    # Gráfico OMIE Evol--------------------------------------------
    st.subheader(f'OMIE Evolution de la minipower :orange[{st.session_state.mes_miniporra_select}]',divider='rainbow')
    graf_omie = omie_mes_apuesta(df_omie_total_mes, media_omie, omie_max)
    st.plotly_chart(graf_omie, key = 'graf1')

    #VIRTUAL MVPSTARPOWERS DEL MES------------------------------------------------------------------
    st.subheader('Listado de VirtualMVPStarPowers del mes',divider='rainbow')
    c1, c2, c3 = st.columns(3)
    #altura_1 = 425 if dias_mes == 31 else None
    altura_1 = 425 if dias_mes == 31 else 400
    with c1:
        st.dataframe(df_bloque_1, hide_index=True, width='stretch', height = altura_1,
        #st.dataframe(df_bloque_1, hide_index=True, width='stretch', height = altura_1,
                    column_config={
                        'dia':st.column_config.Column(width=None),
                        'virtual_MVP':st.column_config.Column(width='medium'),
                    })
    with st.container():
        with c2:
            st.dataframe(df_bloque_2, hide_index=True,width='stretch',
                        column_config={
                            'dia':st.column_config.Column(width=None),
                            'virtual_MVP':st.column_config.Column(width='medium'), 
                        })
    with st.container():
        with c3:
            st.dataframe(df_bloque_3, hide_index=True,width='stretch',
                        column_config={
                            'dia':st.column_config.Column(width=None),
                            'virtual_MVP':st.column_config.Column(width='medium'), 
                        })
            

# LISTADO POWER RANGE+++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++
with tab2:
    st.subheader('Listado PowerRange', divider='rainbow')
    st.info('Aquí puedes encontrar la horquilla con valor inferior y superior de la media que debe darse de OMIE para los días restantes.',icon="ℹ️")
    with st.container():
            c1,c2,c3,c4=st.columns(4)
            with c1:
                #st.metric('Mes apuesta', value=mes_miniporra)
                st.metric('Mes apuesta', value=st.session_state.mes_miniporra_select)
            with c3:
                st.metric('Día ultimo registro', value=ultimo_registro_omie.day)
            with c2:
                st.metric('Núm. participantes', value=num_participantes)    
            with c4:
                st.metric('Media OMIE', value=media_omie)


    #calculamos la suma de OMIE en los dias transcurridos
    suma_pool=media_omie*ultimo_registro_omie.day
    dias_mes=len(df_virtual)
    dias_faltantes=dias_mes - ultimo_registro_omie.day


    df_powerrange=df_ranking_powerrange.drop(columns=['desvio','desvio_%'])         
    df_powerrange['dif_siguiente']=df_powerrange['apuesta']-df_powerrange['apuesta'].shift(-1)       
    df_powerrange['lim_inf']=round(df_powerrange['apuesta']-df_powerrange['dif_siguiente']/2,2)
    df_powerrange['lim_sup']=df_powerrange['lim_inf'].shift(1)
    df_powerrange['omie_sup']=round((dias_mes*df_powerrange['lim_sup']-suma_pool)/dias_faltantes,2)
    df_powerrange['omie_inf']=df_powerrange['omie_sup'].shift(-1)

    df_powerrange_styled=(
        df_powerrange.style
        .format({
            'apuesta':'{:.2f}',
            'lim_inf':'{:.2f}',
            'lim_sup':'{:.2f}',
            'omie_inf':'{:.2f}',
            'omie_sup':'{:.2f}',
        })
    )



    st.dataframe(df_powerrange_styled, hide_index=True,width='stretch',
                column_order=('posicion','nombre','apuesta','lim_inf','lim_sup','omie_inf','omie_sup')
                )

    # Distribución de las apuestas
    st.subheader('Distribución de las apuestas', divider='rainbow')
    apuestas_distribucion = df_powerrange[['nombre', 'apuesta']].copy()
    apuestas_distribucion['apuesta'] = pd.to_numeric(apuestas_distribucion['apuesta'], errors='coerce')
    apuestas_distribucion = apuestas_distribucion.dropna(subset=['apuesta'])

    if apuestas_distribucion.empty:
        st.info('No hay apuestas disponibles para representar.')
    else:
        media_apuestas = apuestas_distribucion['apuesta'].mean()
        mediana_apuestas = apuestas_distribucion['apuesta'].median()
        desviacion_apuestas = apuestas_distribucion['apuesta'].std(ddof=0)

        col_media, col_mediana = st.columns(2)
        col_media.metric('Media apuestas', f'{media_apuestas:.2f} €/MWh')
        col_mediana.metric('Mediana apuestas', f'{mediana_apuestas:.2f} €/MWh')

        num_bins = max(5, min(15, round(math.sqrt(len(apuestas_distribucion)))))
        figura_distribucion = go.Figure()
        figura_distribucion.add_trace(go.Histogram(
            x=apuestas_distribucion['apuesta'],
            nbinsx=num_bins,
            histnorm='probability density',
            name='Apuestas',
            marker_color='#636EFA',
            opacity=0.55,
            hovertemplate='Apuesta: %{x:.2f} €/MWh<extra></extra>',
        ))

        if desviacion_apuestas > 0:
            limite_inferior = min(
                apuestas_distribucion['apuesta'].min(),
                media_apuestas - 3 * desviacion_apuestas,
            )
            limite_superior = max(
                apuestas_distribucion['apuesta'].max(),
                media_apuestas + 3 * desviacion_apuestas,
            )
            paso = (limite_superior - limite_inferior) / 199
            eje_x = [limite_inferior + paso * indice for indice in range(200)]
            densidad = [
                math.exp(-0.5 * ((valor - media_apuestas) / desviacion_apuestas) ** 2)
                / (desviacion_apuestas * math.sqrt(2 * math.pi))
                for valor in eje_x
            ]
            figura_distribucion.add_trace(go.Scatter(
                x=eje_x,
                y=densidad,
                mode='lines',
                name='Campana de Gauss',
                line=dict(color='#00CC96', width=3),
                hoverinfo='skip',
            ))

        figura_distribucion.add_vline(
            x=media_apuestas,
            line_color='#EF553B',
            line_width=2,
            annotation_text=f'Media: {media_apuestas:.2f}',
            annotation_position='top left',
        )
        figura_distribucion.add_vline(
            x=mediana_apuestas,
            line_color='#AB63FA',
            line_width=2,
            line_dash='dash',
            annotation_text=f'Mediana: {mediana_apuestas:.2f}',
            annotation_position='top right',
        )
        if pd.notna(media_omie) and math.isfinite(float(media_omie)):
            spot_omie = float(media_omie)
            figura_distribucion.add_vline(
                x=spot_omie,
                line_color='#FFD700',
                line_width=2,
                annotation_text=f'Spot OMIE: {spot_omie:.2f} €/MWh',
                annotation_position='top right',
            )
            # Incluir el spot en el eje aunque quede fuera de las apuestas.
            figura_distribucion.add_trace(go.Scatter(
                x=[spot_omie],
                y=[0],
                mode='markers',
                marker=dict(opacity=0),
                showlegend=False,
                hoverinfo='skip',
            ))
        figura_distribucion.add_trace(go.Scatter(
            x=apuestas_distribucion['apuesta'],
            y=[0] * len(apuestas_distribucion),
            mode='markers',
            name='Participantes',
            text=apuestas_distribucion['nombre'],
            marker=dict(color='#FFA15A', size=9, symbol='line-ns-open'),
            hovertemplate='%{text}<br>%{x:.2f} €/MWh<extra></extra>',
        ))
        figura_distribucion.update_layout(
            xaxis_title='Apuesta (€/MWh)',
            yaxis_title='Densidad',
            barmode='overlay',
            hovermode='closest',
            legend=dict(orientation='h', yanchor='bottom', y=1.12, xanchor='left', x=0),
            margin=dict(t=90, b=40),
        )
        st.plotly_chart(figura_distribucion, width='stretch', key='distribucion_powerrange')



# CLASIFICACIÓN GENERAL Y BATES A OMIP++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++
with tab3:

    
    st.info('**Explicación**\n\n' 
        'Aquí tenemos a los aspirantes al **:orange[MVPStarPower]** según el año seleccionado, ordenados de menor a mayor desvío medio en porcentaje.  '
        'Por defecto se eliminan hasta los dos peores resultados si se han realizado más de :orange[10] predicciones. \n\n'
        'Pero opcionalmente puedes visualizar una clasificación alternativa sólo para aquellos **:orange[StarPowers]** con todas las predicciones realizadas \n\n'
        'Verás cómo la cosa cambia sustancialmente. \n'
        , icon = "ℹ️")
    col1, col2 = st.columns(2)
    with col1:
        
        if 'doce_meses' not in st.session_state:
            st.session_state.doce_meses = False

        año_spo_selected = st.selectbox('Selecciona el año', options=['2026','2025','2024'])
        #if año_spo_selected == '2024':
        st.toggle('Prueba con los 12 meses', key='doce_meses')
        #nos quedamos con las dos últimas cifras del año, rollo 24 ó 25
        sufijo_año_spo = str(año_spo_selected)[-2:]
    

    #df_omie_omip = obtener_omie_omip(df_omie_mensual, combo_omip)
    penalizar_no_cubrirse = st.session_state.get(
        'payoffs_penalizar_no_cubrirse', False
    )
    df_ranking_mensual, df_acum_porc, df_omie_mensual_total, df_omie_mensual, df_ranking_mensual_podio, df_ranking_mensual, df_payoffs = resultados_mensuales(
        df_omie_diario, sufijo_año_spo, combo_omip,
        penalizar_no_cubrirse=penalizar_no_cubrirse,
    )

    
    df_porra_desvios_porc, lista_starpowers, num_starpowers, ultimo_mes_porra, num_meses_porra = obtener_clasificacion_porc(df_acum_porc, sufijo_año_spo)
    graf_clasificacion = grafico_clasificacion(df_porra_desvios_porc)

    st.metric('Num. StarPowers', num_starpowers)
    st.plotly_chart(graf_clasificacion, width='stretch')

    st.subheader("Y tú, ¿bates a OMIP?",divider='rainbow')
    st.info(f'**:orange[Superpower]**: Selecciona tu **:orange[nombre]** y sabrás si bates a OMIP en la lucha por el **:orange[MVPStarPower20{sufijo_año_spo}]**. Recuerda que se han eliminado tus dos peores resultados si procede. Con OMIP se ha hecho exactamente lo mismo. La lista está ordenada alfabéticamente.',icon="ℹ️")
    lista_starpowers_ordenada=sorted(lista_starpowers)
    lista_starpowers_ordenada.insert(0,'')

    nombre_seleccionado=st.selectbox('Búscate',options=lista_starpowers_ordenada)
    #st.toggle('Prueba con los 12 meses')
    
    df_omie_omip = obtener_omie_omip(df_omie_mensual, combo_omip)
    graf_omie_omip = grafico_omie_omip(df_omie_omip)

    df_comp_nombre_omip_melted, media_jugador, media_omip = obtener_comparativa(nombre_seleccionado, df_porra_desvios_porc, df_omie_omip, num_meses_porra, ultimo_mes_porra, sufijo_año_spo)
    if nombre_seleccionado != '':
        
        dif_jugador_omip=round(media_jugador - media_omip, 1)
        
        if dif_jugador_omip < 0: #gana jugador

            if 'nombre_seleccionado_anterior' not in st.session_state:
                st.session_state.nombre_seleccionado_anterior=None
            if st.session_state.nombre_seleccionado_anterior !=nombre_seleccionado:
                #st.balloons()
                autoplay_audio("Niños.mp3")
                st.balloons()

                st.session_state.nombre_seleccionado_anterior= nombre_seleccionado

        col201,col202,col203=st.columns(3)
        with col201:
            st.metric('Media OMIP', value=f'{media_omip}%')
            
        with col202:
            st.metric('Media jugador',value=f'{media_jugador}%', delta=f'{dif_jugador_omip}%', delta_color='inverse')

    graf_comparativo = grafico_comparativo(df_comp_nombre_omip_melted, nombre_seleccionado)
    st.plotly_chart(graf_comparativo)

    st.subheader('SuperPowerOMIE: Más que un juego', divider = 'rainbow')
    st.info(('Mira el gráfico de abajo. Comparamos OMIE con OMIP en valores de desvío en €. '
             '**:red[Rojo]** significa que OMIP supera a OMIE y **:green[Verde]** al revés. '
             'Ahora imagina que hiciste cierres en base a OMIP...')
             , icon = "ℹ️")
    
    st.plotly_chart(graf_omie_omip)

with tab_payoffs:
    st.subheader('Tabla de payoffs', divider = 'rainbow')
    st.info(('Mira la tabla de abajo. Aquí tienes tus ganancias o pérdidas en función de tus coberturas OMIP. '
             '**:red[Rojo]** significa pérdidas y **:green[Verde]** son ganancias. '
             'En euros.')
             , icon = "ℹ️")
    
    solo_aspirantes = st.toggle('Sólo aspirantes al MVPStarPower')
    st.toggle(
        'Penalización por no cubrirse',
        key='payoffs_penalizar_no_cubrirse',
        help=(
            'Cuando OMIE supera OMIP, una predicción por debajo de OMIP '
            'recibe el diferencial negativo OMIP − OMIE, en euros.'
        ),
    )
    datos_payoffs, estilo_payoffs = df_payoffs
    if solo_aspirantes:
        datos_payoffs = datos_payoffs.loc[datos_payoffs.index.isin(lista_starpowers)]
    st.dataframe(estilo_payoffs(datos_payoffs), height=38 + 35 * len(datos_payoffs))

# ESTADÍSTICAS-------------------------------------------------------------------------------
with tab4:
    st.info('En este apartado encontrarás los podios ganadores de cada **:orange[Mini Power OMIE]**',icon="ℹ️")

    iconos = {1: "🏆", 2: "🥈", 3: "🥉"}
    df_ranking_mensual_podio = df_ranking_mensual_podio.rename(columns={pos: f"{iconos[pos]} {pos}°" for pos in [1, 2, 3]})

    def resaltar_nombre(nombre):
        color = 'background-color:yellow' if nombre == st.session_state.nombre else ''
        return color

    df_podios_24 = df_ranking_mensual_podio[df_ranking_mensual_podio['mes_apuesta'].str.contains('24')]
    df_podios_24 = df_podios_24.style.map(resaltar_nombre, subset=[f"{iconos[1]} 1°", f"{iconos[2]} 2°", f"{iconos[3]} 3°"])

    df_podios_25 = df_ranking_mensual_podio[df_ranking_mensual_podio['mes_apuesta'].str.contains('25')]
    df_podios_25 = df_podios_25.style.map(resaltar_nombre, subset=[f"{iconos[1]} 1°", f"{iconos[2]} 2°", f"{iconos[3]} 3°"])

    df_podios_26 = df_ranking_mensual_podio[df_ranking_mensual_podio['mes_apuesta'].str.contains('26')]
    df_podios_26 = df_podios_26.style.map(resaltar_nombre, subset=[f"{iconos[1]} 1°", f"{iconos[2]} 2°", f"{iconos[3]} 3°"])

    st.subheader('Podios de la SUPER POWER OMIE 2026')
    st.dataframe(df_podios_26, width='stretch', hide_index=True, height=470)
    st.subheader('Podios de la SUPER POWER OMIE 2025')
    st.dataframe(df_podios_25, width='stretch', hide_index=True, height=470)
    st.subheader('Podios de la SUPER POWER OMIE 2024')
    st.dataframe(df_podios_24, width='stretch', hide_index=True, height=470)

    if st.session_state.nombre != 'Invitad@':
        st.subheader('Tus posiciones de cada MINI POWER OMIE')
        st.info('En este apartado encontrarás tus resultados en cada **:orange[MinipowerOMIE]**',icon="ℹ️")
        #st.dataframe(df_ranking_mensual, hide_index=True, width='stretch', height=520)
        st.data_editor(df_ranking_mensual, hide_index=True, width='stretch', height=525,
                       column_config={
                           'apuesta' : st.column_config.NumberColumn(format = '%.2f'),
                           'omie' : st.column_config.NumberColumn(format = '%.2f'),
                           'desvio' : st.column_config.NumberColumn(format = '%.2f'),
                           'desvio_%' : st.column_config.NumberColumn(format = '%.2f'),
                       }
                       )






# OMIP ++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++

with tab5:

    hoy  =datetime.now().date()
    mes_hoy = hoy.month
    año_hoy = hoy.year

    #st.session_state.df_historicos_FTB, ultimo_registro = obtener_historicos()
    #df_FTB = obtener_FTB(st.session_state.ultimo_registro)

    ##df_FTB_mensual, di_mesaño, li_entregas_2425, li_mesaño = obtener_meff_mensual(df_FTB)
    
    print(li_entregas_2425)
    index_mes_porra = (
        li_entregas_2425.index(st.session_state.mes_miniporra_select)
        if st.session_state.mes_miniporra_select in li_entregas_2425
        else max(len(li_entregas_2425) - 1, 0)
    )

    st.info('En este apartado encontrarás información sobre OMIP y su evolución',icon="ℹ️")
    # seleccion del mes a visualiar la evolución de OMIP
    entrega_seleccion = st.selectbox('Selecciona el mes a visualizar', options = li_entregas_2425, index = index_mes_porra)
    
    print(f'Mes entrega seleccionado para gráfico OMIP: {entrega_seleccion}')

    num_mes_entrega_seleccion = di_mesaño[entrega_seleccion]
    #st.write(df_omie_mensual)
    graf_futuros, omie_entrega, omip_entrega, omip_entrega_menos1, df_FTB_mensual_entrega = obtener_datos_mes_entrega(df_FTB_mensual, num_mes_entrega_seleccion, entrega_seleccion, df_omie_mensual_total)

    #df_omie_diario = obtener_omie_diario()
    #st.write(df_omie_diario)

    if omie_entrega != None:
        df_omie_diario_entrega_rango = omie_diario(df_omie_diario, entrega_seleccion, omip_entrega_menos1)
        #st.write(df_omie_diario_entrega_rango)
    
    st.subheader(f'OMIP vs OMIE en **:orange[{entrega_seleccion}]**', divider = 'rainbow')
    st.caption(f'Fecha último registro OMIP disponible: :blue[{st.session_state.ultimo_registro_omip.strftime("%d.%m.%Y")}]')
    #primera fila de indicadores
    col101,col102,col103=st.columns(3)
    with col101:
        st.metric('OMIE media', value = omie_entrega)
    with col102:
        st.metric('OMIP (mes anterior)',value=omip_entrega_menos1, help='Valor medio de OMIP de los últimos tres dias del mes anterior. Valor estático y usado en la sección ¿Bates a OMIP?.')
    with col103:
        if omie_entrega!=None:
            dif_omipm1_omie=round(omip_entrega_menos1-omie_entrega,2)
            delta_dif_m1=round((dif_omipm1_omie/omie_entrega)*100,2)
            st.metric('Diferencia', value=dif_omipm1_omie,delta=f'{delta_dif_m1}%')

    # Segunda fila de indicadores
    col111,col112,col113=st.columns(3)
    #with col111:
        #actualizar_meff = st.button('Actualizar MEFF', width='stretch')
        #if actualizar_meff:
        #    st.session_state.meff=True
            #obtener_FTB.clear()
            #st.rerun()
    with col112:
        st.metric('OMIP (mes en curso)',value=omip_entrega, help='Valor medio de OMIP de los tres últimos días disponibles durante el mes en curso. Es un valor dinámico.')
    with col113:
        if omie_entrega!=None:
            dif_omip_omie=round(omip_entrega-omie_entrega,2)
            delta_dif=round((dif_omip_omie/omie_entrega)*100,2)
            st.metric('Diferencia', value=dif_omip_omie,delta=f'{delta_dif}%')

    st.subheader(f'Evolución de OMIP para el mes de **:orange[{entrega_seleccion}]**', divider = 'rainbow')
    st.write (graf_futuros)

    #st.session_state.meff


# APUESTAS --------------------------------------------------------------------------------------------------------------------------------
#provisional
mes_apuesta = None
#mes_apuesta = 'dic-26'


with tab6:

    
    
    infogen_apuesta=st.empty()
    infoper_apuesta=st.empty()
    infoper1_apuesta=st.empty()        
    intro_apuesta=st.empty()

    # info general sobre el estado de la apertura o cierre
    if mes_apuesta is None:
        infogen_apuesta.info('Plazo cerrado.')
        if st.session_state.nombre=='Invitad@':
            infoper_apuesta.error('¡Regístrate para poder realizar predicciones!')
    else:
        infogen_apuesta.info(f'¡Plazo abierto para la minipoweromie {mes_apuesta}!')
    

        if st.session_state.nombre=='Invitad@':
            infoper_apuesta.error('¡Regístrate para poder realizar predicciones!')
        else:
            #ws, df_apuestas, df_apuestas_select = obtener_apuestas()
            #df con las apuestas del mes_apuesta, usado para comprobar que no se repite ninguna 
            #df_mes_apuesta=df_apuestas[df_apuestas['mes_apuesta']==mes_apuesta]
            #df con todas las apuestas del usuario pero invertidas (la última es la primera), usado para visualización
            #df_apuestas_user=df_apuestas[df_apuestas['nombre']==st.session_state.nombre].iloc[::-1]
            #df usado para borrar en caso de actualizar la apuesta
            #df_apuesta_user=df_apuestas[(df_apuestas['mes_apuesta']==mes_apuesta) & (df_apuestas['nombre']==st.session_state.nombre)]

            #df_apuesta_user, df_apuestas_user, df_mes_apuesta, ws, st.session_state.df_apuestas = obtener_apuestas_mes(mes_apuesta)
            df_apuesta_user, df_apuestas_user, df_mes_apuesta = obtener_apuestas_mes(mes_apuesta)
            # usamos el df del usuario
            # comprobamos primero si ya ha apostado para el mes_apuesta
            if mes_apuesta in df_apuestas_user['mes_apuesta'].values:
                infoper_apuesta.warning(f'Ya tienes la predicción realizada para {mes_apuesta}. Puedes modificarla hasta el cierre de las mismas.')
                infoper1_apuesta.dataframe(df_apuesta_user, hide_index=True, width='stretch',
                                column_config={
                                    'apuesta': st.column_config.NumberColumn(format = '%.2f')
                                    }
                                )
                #fila a borrar en el sheets de apuestas
                apuesta_borrar=int(df_apuesta_user.index[0] + 2)
            else:
                infoper_apuesta.warning(f'Todavía no tienes realizada la predicción para {mes_apuesta}. Puedes añadirla y modificarla hasta el cierre de las mismas.')
            
                
            form_apuesta=intro_apuesta.form('Formulario de introducción de predicciones')
            with form_apuesta:
                verif_apuesta=st.empty()
                apuesta=st.number_input(f'Introduce el valor de la predicción para la #minipower {mes_apuesta}', min_value=0.00, step=.01, format='%0.2f')
                # comprobamos segundo que no hay una apuesta igual para ese mes_apuesta
                
                

                boton_apostar=st.form_submit_button('Registrar o actualizar predicción', width='stretch', type='primary')
                if boton_apostar:
                        #df_apuestas, df_apuestas_select=obtener_apuestas()
                        if apuesta in df_mes_apuesta['apuesta'].values:
                            verif_apuesta.error('Valor de predicción ya realizado. Por favor, ingresa una nueva!')
                        else:
                            verif_apuesta.success('Predicción válida. Registrando...')
                            if not df_apuesta_user.empty:
                                #ws.delete_rows(apuesta_borrar)
                                st.session_state.worksheet_apuestas.delete_rows(apuesta_borrar)
                            ahora=datetime.now()
                            fecha_registro=ahora.strftime('%Y-%m-%d %H:%M:%S')
                            # accedemos al sheets de apuestas
                            
                            #spreadsheet_id_apuestas = '1y3Zd6phwut0yDKX8rB_t7xvJ6J3pLV95P6VQxvl3fu8'
                            #worksheet_apuestas, df_apuestas = acceder_google_sheets(spreadsheet_id_apuestas)

                            nuevo_apuesta=[mes_apuesta, st.session_state.nombre, f'{apuesta:.2f}', fecha_registro,]
                            #ws.append_row(nuevo_apuesta)
                            st.session_state.worksheet_apuestas.append_row(nuevo_apuesta)
                            
                            #worksheet_apuestas.append_row(nuevo_apuesta)
                            cargar_apuestas()

                            #comprobamos el registro de la apuesta
                            #worksheet_apuestas, df_apuestas = acceder_google_sheets(spreadsheet_id_apuestas)
                            #df_apuesta_user, df_apuestas_user, df_mes_apuesta, ws, df_apuestas = obtener_apuestas_mes(mes_apuesta)
                            df_apuesta_user, df_apuestas_user, df_mes_apuesta = obtener_apuestas_mes(mes_apuesta)
                            #df_apuestas_user=df_apuestas[df_apuestas['nombre']==st.session_state.nombre].iloc[::-1]
                            infoper_apuesta.warning(f'Ya tienes la predicción realizada para {mes_apuesta}. Puedes modificarla hasta el cierre de las mismas.')
                            infoper1_apuesta.dataframe(df_apuesta_user, hide_index=True, width='stretch',
                                column_config={
                                    'apuesta': st.column_config.NumberColumn(format = '%.2f')
                                    }
                                )
                            verif_apuesta.success('Predicción verificada!')
                            #st.dataframe(df_apuestas_user, hide_index=True, width='stretch',
                            #    column_config={
                            #        'apuesta': st.column_config.NumberColumn(format = '%.2f')
                            #        }
                            #    )
    
    





if st.button('Salir'):
    st.session_state.nombre = None
    st.switch_page('spo.py')

