import gspread
from google.oauth2.service_account import Credentials
import pandas as pd
import streamlit as st
from datetime import datetime
import time
from gspread.exceptions import APIError


#ESTE CÓDIGO ES PARA PERMITIR EL ACCESO A LOS GOOGLE SHEETS DEL DRIVE
def autenticar_google_sheets():
    # Rutas y configuraciones
    SCOPES = ['https://www.googleapis.com/auth/spreadsheets']
    CREDENTIALS_CONTENT = st.secrets['GOOGLE_SHEETS_CREDENTIALS']
    # Autenticación
    credentials = Credentials.from_service_account_info(CREDENTIALS_CONTENT, scopes=SCOPES)
    st.session_state.client = gspread.authorize(credentials)

    return st.session_state.client


#ESTE CÓDIGO ES PARA ACCEDER A LOS DIFERENTES SHEETS - TODO EL CONTENIDO
def _ejecutar_sheets_con_reintentos(operacion, intentos=3, espera=5):
    """Reintenta solo errores temporales de Google Sheets."""
    for intento in range(intentos):
        try:
            return operacion()
        except APIError as error:
            codigo = getattr(getattr(error, "response", None), "status_code", None)
            if codigo not in {429, 500, 502, 503, 504} or intento == intentos - 1:
                raise
            time.sleep(espera)


def acceder_google_sheets(spreadsheet_id):
    def leer_hoja():
        sheet = st.session_state.client.open_by_key(spreadsheet_id)
        worksheet = sheet.sheet1
        return worksheet, pd.DataFrame(worksheet.get_all_records())

    return _ejecutar_sheets_con_reintentos(leer_hoja)

def acceder_google_sheets_parcial(spreadsheet_id): 
    """
    MONTAMOS UN DF EXTRAIDO DE SHEETS TELEMINDEX CON LA ESTRUCTURA SIMILAR AL DF OMIE DE ESIOS API REE
    """
    sheet = st.session_state.client.open_by_key(spreadsheet_id)
    
    # Primera hoja por defecto
    worksheet = sheet.sheet1  
    # Obtener los datos como DataFrame
    col_A = worksheet.col_values(1)  # fecha
    col_B = worksheet.col_values(2) #año 
    col_C = worksheet.col_values(3) #mes
    col_I = worksheet.col_values(9)  # spot
    # Une en DataFrame
    df = pd.DataFrame({'datetime': col_A[1:], 'omie': col_I[1:], 'mes': col_C[1:], 'año': col_B[1:]})  # col_A[0] es encabezado

    # Procesa como antes
    df['datetime'] = pd.to_datetime(df['datetime'], errors='coerce')
    df['omie'] = pd.to_numeric(df['omie'], errors='coerce')
    df['año'] = pd.to_numeric(df['año'], errors='coerce')
    df['mes'] = pd.to_numeric(df['mes'], errors='coerce')
    df_filtrado = df[df['datetime'].dt.year >= 2024]
    
    return worksheet, df_filtrado


def obtener_primer_mes_elegible(fecha=None):
    fecha = fecha or datetime.now()
    mes = fecha.month + 1
    año = fecha.year
    if mes == 13:
        mes = 1
        año += 1
    meses = ('ene', 'feb', 'mar', 'abr', 'may', 'jun', 'jul', 'ago', 'sep', 'oct', 'nov', 'dic')
    return f'{meses[mes - 1]}-{año % 100:02d}'


def _hoja_participantes_coberpower():
    spreadsheet_id = st.secrets['ID_DRIVE_USERS_COBERPOWER']
    return st.session_state.client.open_by_key(spreadsheet_id).sheet1


def cargar_participantes_coberpower():
    """Lee nombre, primer mes elegible y estado en el orden usado al inscribirse."""
    columnas = ['nombre', 'primer_mes_elegible', 'estado']
    filas = _ejecutar_sheets_con_reintentos(
        lambda: _hoja_participantes_coberpower().get('B2:D'),
    )
    registros = [dict(zip(columnas, fila)) for fila in filas if fila and str(fila[0]).strip()]
    return pd.DataFrame.from_records(registros, columns=columnas)


def inscribir_en_coberpower(nombre):
    """Añade al usuario al registro de Coberpower si aún no participa."""
    worksheet = _hoja_participantes_coberpower()
    registros = worksheet.get_all_records()
    df_participantes = pd.DataFrame(registros)

    if not df_participantes.empty and nombre in df_participantes['nombre'].values:
        return False, None

    ahora = datetime.now()
    primer_mes_elegible = obtener_primer_mes_elegible(ahora)
    worksheet.append_row([
        ahora.strftime('%Y-%m-%d %H:%M:%S'),
        nombre,
        primer_mes_elegible,
        'ACTIVO',
    ])
    return True, primer_mes_elegible

if 'client' not in st.session_state:
    #client=
    st.session_state.client=autenticar_google_sheets()
