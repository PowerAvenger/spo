import unittest

import pandas as pd

from apuestas import agrupar_omie_horario
from coberturas import (
    calcular_ranking_minicober,
    graficar_ahorro_minicober,
    graficar_spot_minicober,
    liquidar_minicober,
    spot_publicado_del_mes,
)


class MiniCoberTest(unittest.TestCase):
    def test_promedia_cuartos_y_conserva_las_dos_horas_del_cambio_de_otoño(self):
        momentos = pd.date_range('2027-10-31 00:00', periods=9, freq='15min', tz='UTC')
        datos = pd.DataFrame({
            'datetime': momentos,
            'omie': [10, 20, 30, 40, 50, 60, 70, 80, 90],
        })

        horario = agrupar_omie_horario(datos)

        self.assertEqual(horario['omie'].tolist(), [25.0, 65.0])
        self.assertEqual(horario['hora'].dt.strftime('%H:%M %z').tolist(), [
            '02:00 +0200', '02:00 +0100',
        ])

    def test_liquida_un_mwh_por_hora_y_respeta_cuando_empieza_cada_cierre(self):
        horario = pd.DataFrame({
            'hora': pd.to_datetime([
                '2027-01-01 00:00', '2027-01-01 01:00', '2027-01-01 02:00', '2027-02-01 00:00',
            ]).tz_localize('Europe/Madrid'),
            'omie': [80, 100, 120, 999],
        })
        participantes = pd.DataFrame([
            ('Cubierto', 'ene-27', 'ACTIVO'),
            ('Mixto', 'ene-27', 'ACTIVO'),
            ('Abierto', 'ene-27', 'ACTIVO'),
            ('Sin precio', 'ene-27', 'ACTIVO'),
            ('Alta posterior', 'feb-27', 'ACTIVO'),
        ], columns=['nombre', 'primer_mes_elegible', 'estado'])
        cierres = pd.DataFrame([
            ('Cubierto', 'ene-27', '2026-12-29 12:00:00', 100, 70),
            ('Mixto', 'ene-27', '2026-12-30 12:00:00', 60, 100),
            ('Mixto', 'ene-27', '2027-01-01 01:05:00', 20, 90),
            ('Mixto', 'ene-27', '2027-01-01 03:00:00', 20, 85),
            ('Abierto', 'ene-27', '2026-12-30 13:00:00', 0, ''),
            ('Sin precio', 'ene-27', '2026-12-30 12:00:00', 20, ''),
        ], columns=['nombre', 'entrega', 'fecha_operacion', 'porcentaje_cubierto', 'precio_cierre'])

        spot, horas, cerrado = spot_publicado_del_mes(
            horario, 'ene-27', pd.Timestamp('2027-01-01 03:15', tz='Europe/Madrid'),
        )
        ranking, detalles = liquidar_minicober(spot, cierres, participantes, 'ene-27')

        self.assertEqual(horas, 24)
        self.assertFalse(cerrado)
        self.assertEqual(spot.tolist(), [80, 100, 120])
        self.assertEqual(ranking['nombre'].tolist(), ['Cubierto', 'Mixto', 'Abierto', 'Sin precio'])
        self.assertEqual(ranking['coste_total'].iloc[:3].tolist(), [210.0, 294.0, 300.0])
        self.assertEqual(ranking['coste_medio'].iloc[:3].tolist(), [70.0, 98.0, 100.0])
        self.assertAlmostEqual(ranking['cubierto'].iloc[1], 200 / 3)
        self.assertTrue(pd.isna(ranking['posicion'].iloc[-1]))
        self.assertEqual(list(detalles), ['Cubierto', 'Mixto'])
        detalle = detalles['Mixto']
        self.assertEqual(detalle.horario['ahorro'].tolist(), [-12.0, 0.0, 18.0])
        self.assertEqual(detalle.horario['ahorro'].sum(), spot.sum() - ranking['coste_total'].iloc[1])
        self.assertEqual(detalle.horario['spot'].tolist(), [80, 100, 120])
        self.assertEqual(detalle.horario['precio_cobertura'].round(2).tolist(), [100.0, 100.0, 97.5])

        barras, primer_cierre, segundo_cierre = graficar_spot_minicober(spot, detalle.cierres_aplicados).data
        self.assertEqual(barras.type, 'bar')
        self.assertEqual(list(barras.y), [80, 100, 120])
        self.assertEqual(primer_cierre.name, '60,00 % · 100,00 €/MWh')
        self.assertEqual(list(primer_cierre.y), [100, 100])
        self.assertEqual(list(primer_cierre.x), [pd.Timestamp('2026-12-31 23:00'), pd.Timestamp('2027-01-01 02:00')])
        self.assertEqual(segundo_cierre.name, '20,00 % · 90,00 €/MWh')
        self.assertEqual(list(segundo_cierre.y), [90, 90])
        self.assertEqual(list(segundo_cierre.x), [pd.Timestamp('2027-01-01 01:00'), pd.Timestamp('2027-01-01 02:00')])

    def test_mapa_muestra_todos_los_dias_y_las_dos_horas_del_cambio_de_otoño(self):
        horas = pd.to_datetime(['2027-10-31 00:00Z', '2027-10-31 01:00Z'], utc=True)
        detalle = pd.DataFrame(
            {'spot': [80.0, 110.0], 'precio_cobertura': [100.0, 80.0], 'ahorro': [-10.0, 15.0]},
            index=horas.tz_convert('Europe/Madrid'),
        )

        figura = graficar_ahorro_minicober(detalle, 'oct-27')
        mapa = figura.data[0]

        self.assertEqual(list(mapa.x), list(range(1, 32)))
        self.assertEqual(list(mapa.y), ['1', '2', '3', '3 (2.ª)', *map(str, range(4, 25))])
        self.assertTrue(pd.isna(mapa.z[0][0]))
        self.assertEqual(mapa.z[list(mapa.y).index('3')][-1], -10.0)
        self.assertEqual(mapa.z[list(mapa.y).index('3 (2.ª)')][-1], 15.0)
        self.assertEqual((mapa.zmin, mapa.zmax), (-15.0, 15.0))
        self.assertEqual(figura.layout.hoverlabel.font.size, 18)
        self.assertEqual(
            mapa.customdata[list(mapa.y).index('3')][-1],
            '<b>31/10/2027 02:00 CEST</b><br>Precio spot: 80,00 €/MWh'
            '<br>Precio medio cobertura: 100,00 €/MWh<br>Ahorro frente a OMIE: -10,00 €',
        )
        self.assertEqual(
            mapa.customdata[list(mapa.y).index('3 (2.ª)')][-1],
            '<b>31/10/2027 02:00 CET</b><br>Precio spot: 110,00 €/MWh'
            '<br>Precio medio cobertura: 80,00 €/MWh<br>Ahorro frente a OMIE: +15,00 €',
        )

        barras, = graficar_spot_minicober(detalle['spot']).data
        self.assertEqual(barras.x[1] - barras.x[0], pd.Timedelta(hours=1))
        self.assertEqual(list(barras.customdata), ['31/10/2027 02:00 CEST', '31/10/2027 02:00 CET'])

    def test_incluye_tambien_las_horas_publicadas_de_mañana(self):
        horario = pd.DataFrame({
            'hora': pd.date_range('2027-01-01', periods=48, freq='h', tz='Europe/Madrid'),
            'omie': [90.0] * 24 + [110.0] * 24,
        })

        spot, horas, cerrado = spot_publicado_del_mes(
            horario, 'ene-27', pd.Timestamp('2027-01-01 21:15', tz='Europe/Madrid'),
        )

        self.assertEqual(len(spot), 48)
        self.assertEqual(horas, 48)
        self.assertEqual(spot.index[-1], pd.Timestamp('2027-01-02 23:00', tz='Europe/Madrid'))
        self.assertEqual(spot.mean(), 100)
        self.assertFalse(cerrado)

    def test_incluye_decisiones_del_mes_si_el_padron_esta_vacio(self):
        spot = pd.Series(
            [90.0], index=pd.date_range('2027-01-01', periods=1, tz='Europe/Madrid'),
        )
        participantes = pd.DataFrame(columns=['nombre', 'primer_mes_elegible', 'estado'])
        cierres = pd.DataFrame([
            ('Cubierto', 'ene-27', '2026-12-29 12:00:00', 50, 70),
            ('Abierto', 'ene-27', '2026-12-30 13:00:00', 0, ''),
            ('Otro mes', 'feb-27', '2026-12-30 13:00:00', 0, ''),
        ], columns=['nombre', 'entrega', 'fecha_operacion', 'porcentaje_cubierto', 'precio_cierre'])

        ranking = calcular_ranking_minicober(spot, cierres, participantes, 'ene-27')

        self.assertEqual(ranking['nombre'].tolist(), ['Cubierto', 'Abierto'])
        self.assertEqual(ranking['coste_total'].tolist(), [80.0, 90.0])
        self.assertEqual(ranking['mercado'].tolist(), [50.0, 100.0])
        self.assertTrue(calcular_ranking_minicober(spot, pd.DataFrame(), participantes, 'ene-27').empty)

    def test_una_decision_no_sustituye_la_elegibilidad_explicita(self):
        spot = pd.Series(
            [90.0], index=pd.date_range('2027-01-01', periods=1, tz='Europe/Madrid'),
        )
        participantes = pd.DataFrame([
            ('Alta posterior', 'feb-27', 'ACTIVO'),
            ('Baja', 'ene-27', 'INACTIVO'),
            ('Inscrito', 'ene-27', 'ACTIVO'),
        ], columns=['nombre', 'primer_mes_elegible', 'estado'])
        cierres = pd.DataFrame([
            ('Alta posterior', 'ene-27', '2026-12-29 12:00:00', 0, ''),
            ('Baja', 'ene-27', '2026-12-29 12:00:00', 0, ''),
            ('Con cierre', 'ene-27', '2026-12-29 12:00:00', 0, ''),
        ], columns=['nombre', 'entrega', 'fecha_operacion', 'porcentaje_cubierto', 'precio_cierre'])

        ranking = calcular_ranking_minicober(spot, cierres, participantes, 'ene-27')

        self.assertEqual(ranking['nombre'].tolist(), ['Con cierre', 'Inscrito'])
        self.assertEqual(ranking['posicion'].tolist(), [1, 1])
