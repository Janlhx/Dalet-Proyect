# Spec-035: Poda selectiva de memoria L1 en una sola pasada

## Problema
Dalet ya podía borrar recuerdos cuando un usuario se lo pedía (`forget_memory` / `/privacy forget`), pero no tenía criterio propio para dejar atrás átomos `L1` que dejaron de ser ciertos (contradicciones explícitas como *"ya dejé LoL"*, chistes internos que murieron o eventos ya vencidos).

## Objetivo
Permitir que Dalet detecte átomos `L1` obsoletos **dentro de la misma llamada en segundo plano** (`analyze_and_record_memory`, sin costo de una llamada LLM adicional), con guardrails estrictos de seguridad y modo sombra por defecto.

## Diseño
1. **Candidatos filtrados (`get_user_memories_with_ids`):**
   - Solo átomos `L1` del propio `user_id`.
   - Excluye recuerdos manuales/explícitos (`topic` en `manual`, `explicit`, `nombre`, `name`, `identity` o prefijos `recuerda que`, `remember that`, `mi nombre es`, `my name is`).
2. **Señal adicional en Single-Pass Distillation:**
   - Se adjunta al prompt existente la lista compacta de candidatos (`ID | tema | contenido`).
   - El JSON puede incluir `"obsolete_memories": [{"id": <int>, "reason": "contradiction" | "dead_joke" | "expired", "note": "<breve>"}]`.
3. **Guardrails obligatorios:**
   - `MEMORY_PRUNE_MODE`: `"shadow"` (por defecto: **no borra**, solo registra lo que habría borrado para revisión manual) o `"live"` (borra de verdad).
   - `MEMORY_PRUNE_DAILY_LIMIT`: tope diario por usuario (por defecto `3`, reinicio UTC).
   - Máximo `2` recuerdos marcados por turno.
   - Validación estricta: el `id` debe pertenecer a la lista de candidatos enviados para **ese** `user_id` y `reason` debe estar en `{"contradiction", "dead_joke", "expired"}`.
   - Borrado acotado estrictamente con `WHERE UserID = ? AND MemoryID IN (...)` (`delete_user_memories_by_ids`).
4. **Activación segura:**
   - Arranca en `MEMORY_PRUNE_MODE=shadow`.
   - Revisar ~20–30 logs `[MEMORY PRUNE][SHADOW]`; cuando la precisión sea alta (~90%+), pasar a `MEMORY_PRUNE_MODE=live`.
