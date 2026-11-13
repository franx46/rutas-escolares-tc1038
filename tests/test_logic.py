"""Tres pruebas de la lógica principal de rutas escolares."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import app


def alumno(numero, turno="Matutino"):
    return {"alumno": f"Prueba {numero}", "lat": str(21.12 + numero * 0.0001),
            "lon": "-101.68", "turno": turno}


class TestRutas(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        parche = patch.object(app, "DATA_DIR", self.temp.name)
        parche.start()
        self.addCleanup(parche.stop)
        self.datos = app.Datos()
        self.datos.alumnos = []
        self.datos.pagos = []
        self.datos.guardar()

    def test_capacidad_y_turnos(self):
        for i in range(18):
            self.datos.agregar(alumno(i, "Matutino" if i < 16 else "Vespertino"))
        rutas = self.datos.rutas().values()
        self.assertEqual(sum(len(r.paradas) for r in rutas), 18)
        for ruta in self.datos.rutas().values():
            self.assertLessEqual(len(ruta.paradas), app.CAPACIDAD_CAMION)
            self.assertEqual(len({a["turno"] for a in ruta.paradas}), 1)

    def test_importacion_rechaza_coordenadas_invalidas(self):
        archivo = Path(self.temp.name) / "prueba.csv"
        archivo.write_text("alumno,lat,lon,turno\nBien,21.12,-101.68,Matutino\nMal,abc,xyz,Matutino\n",
                           encoding="utf-8")
        self.assertEqual(self.datos.importar_csv(archivo), 1)
        self.assertEqual(len(self.datos.alumnos), 1)

    def test_guarda_y_recarga(self):
        self.datos.agregar(alumno(1))
        self.assertEqual(len(app.Datos().alumnos), 1)


if __name__ == "__main__":
    unittest.main()
