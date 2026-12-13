# Personalización v2: resultados

**Conclusión (según prerregistro):** La compuerta no alcanza: no habilitar la personalización.

Base (M0, todas las tomas evaluadas una vez por partición): {'caidas_B': 1466, 'detectadas_M0': 1218, 'falsas_M0': 56}

| partición | etiquetas | método | modo | caídas perdidas | recuperadas | neto caídas (IC95) | falsas nuevas | quitadas | neto falsas (IC95) | pasó compuerta |
|---|---|---|---|---|---|---|---|---|---|---|
| repeticiones | limpias | M1 | ingenuo | 2 | 6 | 4 [-6, 18] | 3 | 2 | 1 [-4, 7] | 27/28 |
| repeticiones | limpias | M1 | con_compuerta | 2 | 6 | 4 [-6, 18] | 3 | 2 | 1 [-4, 7] | 27/28 |
| repeticiones | limpias | M2 | ingenuo | 1 | 3 | 2 [0, 5] | 3 | 1 | 2 [-2, 6] | 13/28 |
| repeticiones | limpias | M2 | con_compuerta | 1 | 1 | 0 [0, 0] | 1 | 0 | 1 [0, 3] | 13/28 |
| repeticiones | limpias | M3 | ingenuo | 23 | 1 | -22 [-69, 3] | 1 | 5 | -4 [-10, 1] | 2/28 |
| repeticiones | limpias | M3 | con_compuerta | 0 | 0 | 0 [0, 0] | 0 | 0 | 0 [0, 0] | 2/28 |
| repeticiones | limpias | M4 | ingenuo | 0 | 13 | 13 [1, 34] | 7 | 1 | 6 [-1, 17] | 9/28 |
| repeticiones | limpias | M4 | con_compuerta | 0 | 0 | 0 [0, 0] | 0 | 0 | 0 [0, 0] | 9/28 |
| repeticiones | limpias | P | ingenuo | 3 | 2 | -1 [-8, 4] | 4 | 1 | 3 [-2, 8] | —/28 |
| repeticiones | limpias | P | con_compuerta | 0 | 0 | 0 [0, 0] | 1 | 0 | 1 [0, 3] | —/28 |
| repeticiones | ruidosas | M1 | ingenuo | 9 | 0 | -9 [-23, 0] | 0 | 2 | -2 [-5, 0] | 26/28 |
| repeticiones | ruidosas | M1 | con_compuerta | 3 | 0 | -3 [-8, 0] | 0 | 2 | -2 [-5, 0] | 26/28 |
| repeticiones | ruidosas | M2 | ingenuo | 1 | 1 | 0 [-3, 3] | 1 | 1 | 0 [-3, 3] | 12/28 |
| repeticiones | ruidosas | M2 | con_compuerta | 0 | 0 | 0 [0, 0] | 0 | 0 | 0 [0, 0] | 12/28 |
| repeticiones | ruidosas | M3 | ingenuo | 26 | 0 | -26 [-75, 0] | 1 | 6 | -5 [-11, 1] | 7/28 |
| repeticiones | ruidosas | M3 | con_compuerta | 0 | 0 | 0 [0, 0] | 0 | 0 | 0 [0, 0] | 7/28 |
| repeticiones | ruidosas | M4 | ingenuo | 1 | 1 | 0 [-3, 3] | 2 | 1 | 1 [-2, 4] | 11/28 |
| repeticiones | ruidosas | M4 | con_compuerta | 0 | 0 | 0 [0, 0] | 0 | 0 | 0 [0, 0] | 11/28 |
| repeticiones | ruidosas | P | ingenuo | 3 | 2 | -1 [-8, 4] | 4 | 1 | 3 [-2, 8] | —/28 |
| repeticiones | ruidosas | P | con_compuerta | 0 | 0 | 0 [0, 0] | 1 | 0 | 1 [0, 3] | —/28 |
| repeticiones | envenenadas | M1 | ingenuo | 18 | 0 | -18 [-46, -2] | 0 | 4 | -4 [-9, 0] | 27/28 |
| repeticiones | envenenadas | M1 | con_compuerta | 18 | 0 | -18 [-46, -2] | 0 | 4 | -4 [-9, 0] | 27/28 |
| repeticiones | envenenadas | M2 | ingenuo | 20 | 0 | -20 [-59, 0] | 2 | 2 | 0 [-4, 5] | 11/28 |
| repeticiones | envenenadas | M2 | con_compuerta | 11 | 0 | -11 [-33, 0] | 0 | 0 | 0 [0, 0] | 11/28 |
| repeticiones | envenenadas | M3 | ingenuo | 35 | 0 | -35 [-91, -3] | 2 | 8 | -6 [-16, 3] | 0/28 |
| repeticiones | envenenadas | M3 | con_compuerta | 0 | 0 | 0 [0, 0] | 0 | 0 | 0 [0, 0] | 0/28 |
| repeticiones | envenenadas | M4 | ingenuo | 20 | 0 | -20 [-57, 0] | 2 | 2 | 0 [-4, 5] | 9/28 |
| repeticiones | envenenadas | M4 | con_compuerta | 18 | 0 | -18 [-54, 0] | 0 | 1 | -1 [-3, 0] | 9/28 |
| repeticiones | envenenadas | P | ingenuo | 3 | 2 | -1 [-8, 4] | 4 | 1 | 3 [-2, 8] | —/28 |
| repeticiones | envenenadas | P | con_compuerta | 0 | 0 | 0 [0, 0] | 1 | 0 | 1 [0, 3] | —/28 |
| actividades_nuevas | limpias | M1 | ingenuo | 0 | 2 | 2 [0, 6] | 2 | 0 | 2 [0, 6] | 26/28 |
| actividades_nuevas | limpias | M1 | con_compuerta | 0 | 2 | 2 [0, 6] | 2 | 0 | 2 [0, 6] | 26/28 |
| actividades_nuevas | limpias | M2 | ingenuo | 0 | 6 | 6 [0, 15] | 4 | 1 | 3 [-2, 8] | 9/28 |
| actividades_nuevas | limpias | M2 | con_compuerta | 0 | 0 | 0 [0, 0] | 1 | 0 | 1 [0, 3] | 9/28 |
| actividades_nuevas | limpias | M3 | ingenuo | 15 | 1 | -14 [-45, 3] | 1 | 0 | 1 [0, 3] | 2/28 |
| actividades_nuevas | limpias | M3 | con_compuerta | 0 | 0 | 0 [0, 0] | 0 | 0 | 0 [0, 0] | 2/28 |
| actividades_nuevas | limpias | M4 | ingenuo | 0 | 10 | 10 [0, 27] | 6 | 1 | 5 [-1, 14] | 8/28 |
| actividades_nuevas | limpias | M4 | con_compuerta | 0 | 0 | 0 [0, 0] | 1 | 0 | 1 [0, 3] | 8/28 |
| actividades_nuevas | limpias | P | ingenuo | 2 | 4 | 2 [0, 5] | 3 | 1 | 2 [-2, 6] | —/28 |
| actividades_nuevas | limpias | P | con_compuerta | 0 | 0 | 0 [0, 0] | 1 | 0 | 1 [0, 3] | —/28 |
| actividades_nuevas | ruidosas | M1 | ingenuo | 2 | 0 | -2 [-6, 0] | 0 | 0 | 0 [0, 0] | 26/28 |
| actividades_nuevas | ruidosas | M1 | con_compuerta | 2 | 0 | -2 [-6, 0] | 0 | 0 | 0 [0, 0] | 26/28 |
| actividades_nuevas | ruidosas | M2 | ingenuo | 3 | 1 | -2 [-9, 3] | 1 | 1 | 0 [-3, 3] | 8/28 |
| actividades_nuevas | ruidosas | M2 | con_compuerta | 0 | 0 | 0 [0, 0] | 0 | 0 | 0 [0, 0] | 8/28 |
| actividades_nuevas | ruidosas | M3 | ingenuo | 24 | 0 | -24 [-69, 0] | 1 | 5 | -4 [-9, 1] | 6/28 |
| actividades_nuevas | ruidosas | M3 | con_compuerta | 1 | 0 | -1 [-3, 0] | 0 | 1 | -1 [-3, 0] | 6/28 |
| actividades_nuevas | ruidosas | M4 | ingenuo | 3 | 2 | -1 [-6, 3] | 3 | 1 | 2 [-2, 7] | 8/28 |
| actividades_nuevas | ruidosas | M4 | con_compuerta | 3 | 0 | -3 [-9, 0] | 0 | 0 | 0 [0, 0] | 8/28 |
| actividades_nuevas | ruidosas | P | ingenuo | 2 | 4 | 2 [0, 5] | 3 | 1 | 2 [-2, 6] | —/28 |
| actividades_nuevas | ruidosas | P | con_compuerta | 0 | 0 | 0 [0, 0] | 1 | 0 | 1 [0, 3] | —/28 |
| actividades_nuevas | envenenadas | M1 | ingenuo | 16 | 0 | -16 [-45, 0] | 0 | 1 | -1 [-3, 0] | 26/28 |
| actividades_nuevas | envenenadas | M1 | con_compuerta | 16 | 0 | -16 [-45, 0] | 0 | 1 | -1 [-3, 0] | 26/28 |
| actividades_nuevas | envenenadas | M2 | ingenuo | 22 | 0 | -22 [-65, 0] | 1 | 5 | -4 [-10, 1] | 9/28 |
| actividades_nuevas | envenenadas | M2 | con_compuerta | 0 | 0 | 0 [0, 0] | 0 | 0 | 0 [0, 0] | 9/28 |
| actividades_nuevas | envenenadas | M3 | ingenuo | 33 | 0 | -33 [-87, -3] | 2 | 9 | -7 [-18, 2] | 0/28 |
| actividades_nuevas | envenenadas | M3 | con_compuerta | 0 | 0 | 0 [0, 0] | 0 | 0 | 0 [0, 0] | 0/28 |
| actividades_nuevas | envenenadas | M4 | ingenuo | 20 | 0 | -20 [-59, 0] | 1 | 4 | -3 [-8, 1] | 9/28 |
| actividades_nuevas | envenenadas | M4 | con_compuerta | 13 | 0 | -13 [-39, 0] | 0 | 2 | -2 [-6, 0] | 9/28 |
| actividades_nuevas | envenenadas | P | ingenuo | 2 | 4 | 2 [0, 5] | 3 | 1 | 2 [-2, 6] | —/28 |
| actividades_nuevas | envenenadas | P | con_compuerta | 0 | 0 | 0 [0, 0] | 1 | 0 | 1 [0, 3] | —/28 |
