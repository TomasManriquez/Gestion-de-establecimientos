/**
 * Lógica pura del editor de plantillas (ADR-022, S5e). Espeja las reglas R25-R28 de `reminders_templates.py` para
 * avisar mientras se escribe; el servidor las vuelve a exigir al guardar y es quien manda.
 */
export const KINDS = [{ key: 'aviso', label: 'Avisos' }, { key: 'rechazo', label: 'Rechazos' }];
export const VARIABLES = ['instrumento', 'indicador', 'vencimiento', 'dias_habiles', 'plazo'];
export const BLOCK_TYPES = [
  { type: 'texto', label: 'Texto' }, { type: 'medios', label: 'Medios' }, { type: 'nota', label: 'Comentario' },
  { type: 'boton', label: 'Botón' }, { type: 'carpeta', label: 'Carpeta' },
];
export const FIXED_LABEL = { medios: 'Lista de medios', nota: 'Comentario adicional', carpeta: 'Enlace a la carpeta' };
export const LIMITS = { name: 60, subject: 150, blocks: 20, text: 1000, button: 40 };

/** Ejemplo con el que se previsualiza: no es un recordatorio real. */
export const SAMPLE_REMINDER = {
  instrument: 'CDC', indicator_name: 'Inducción de manera oportuna', due_on: '2026-12-18', days_left: 4,
};
export const SAMPLE_ITEMS = [{ text: 'Informe de avance' }, { text: 'Informe de cumplimiento' }];
export const SAMPLE_NOTE = 'Incluir el informe del segundo trimestre.';

export const TEMPLATE_ERRORS = {
  template_kind_invalid: 'El tipo de plantilla no es válido',
  template_name_invalid: 'El nombre es obligatorio (hasta 60 caracteres)',
  template_subject_invalid: 'El asunto es obligatorio, en una sola línea (hasta 150 caracteres)',
  template_blocks_invalid: 'La plantilla necesita entre 1 y 20 bloques',
  template_text_invalid: 'Cada bloque de texto necesita contenido (hasta 1000 caracteres)',
  template_button_invalid: 'El botón necesita un texto (hasta 40 caracteres)',
  unknown_variable: 'Hay una variable desconocida',
  template_missing_mdvs: 'Falta el bloque de medios',
  template_missing_button: 'Falta el botón de entrega',
};

const VAR_RE = /\{([^{}]*)\}/g;
const sameBlock = (a, b) => a.type === b.type && (a.value ?? '') === (b.value ?? '');

/** Plantilla del servidor → borrador editable. */
export function toDraft(t) {
  return {
    id: t.id ?? null, kind: t.kind, name: t.name ?? '', subject: t.subject ?? '', active: t.active !== false, default: Boolean(t.default),
    blocks: (t.blocks ?? []).map((b) => ({ type: b.type, value: b.value ?? '' })),
  };
}

/** Borrador nuevo del tipo indicado: ya válido y con comentario, para que se pueda guardar y ajustar. */
export function newDraft(kind) {
  return {
    id: null, kind, name: 'Nueva plantilla', subject: '{indicador}', active: true, default: false,
    blocks: [{ type: 'texto', value: 'Estimados(as):' }, { type: 'medios', value: '' }, { type: 'nota', value: '' }, { type: 'boton', value: 'Entregar' }],
  };
}

/** Copia sin identidad ni predeterminada: se guarda como plantilla nueva. */
export function duplicateOf(draft) {
  return { ...draft, id: null, name: `${draft.name} (copia)`.slice(0, LIMITS.name), default: false, blocks: draft.blocks.map((b) => ({ ...b })) };
}

export function isDirty(draft, saved) {
  if (!draft) return false;
  if (!saved) return true;
  return draft.name !== saved.name || draft.subject !== saved.subject || draft.active !== saved.active || draft.default !== saved.default
    || draft.blocks.length !== saved.blocks.length || draft.blocks.some((b, i) => !sameBlock(b, saved.blocks[i]));
}

export function unknownVariables(text) {
  return [...(text ?? '').matchAll(VAR_RE)].map((m) => m[1]).filter((v) => !VARIABLES.includes(v));
}

/**
 * Errores que impiden guardar (`errors`, por campo) y avisos que no lo impiden (`warnings`). Mismas reglas que el
 * servidor: R25 (campos y variables), R26 (medios y botón obligatorios) y R27 (sin comentario solo se advierte).
 */
export function validateDraft(d) {
  const errors = {};
  const warnings = [];
  if (!d.name.trim() || d.name.length > LIMITS.name) errors.name = TEMPLATE_ERRORS.template_name_invalid;
  if (!d.subject.trim() || d.subject.length > LIMITS.subject || /[\r\n]/.test(d.subject)) errors.subject = TEMPLATE_ERRORS.template_subject_invalid;
  if (d.blocks.length < 1 || d.blocks.length > LIMITS.blocks) errors.blocks = TEMPLATE_ERRORS.template_blocks_invalid;
  const texts = [d.subject];
  d.blocks.forEach((b, i) => {
    if (b.type === 'texto') {
      if (!b.value.trim() || b.value.length > LIMITS.text) errors[`block-${i}`] = TEMPLATE_ERRORS.template_text_invalid;
      texts.push(b.value);
    }
    if (b.type === 'boton' && (!b.value.trim() || b.value.length > LIMITS.button)) errors[`block-${i}`] = TEMPLATE_ERRORS.template_button_invalid;
  });
  const unknown = texts.flatMap(unknownVariables)[0];
  if (unknown !== undefined) errors.variable = `La variable {${unknown}} no existe`;
  const has = (t) => d.blocks.some((b) => b.type === t);
  if (!has('medios')) errors.medios = TEMPLATE_ERRORS.template_missing_mdvs;
  if (!has('boton')) errors.boton = TEMPLATE_ERRORS.template_missing_button;
  if (!has('nota')) warnings.push('no_note_block');
  return { errors, warnings, ok: Object.keys(errors).length === 0 };
}

export const addBlock = (blocks, type) => (blocks.length >= LIMITS.blocks ? blocks
  : [...blocks, { type, value: type === 'boton' ? 'Entregar' : '' }]);
export const removeBlock = (blocks, i) => blocks.filter((_, j) => j !== i);
export function moveBlock(blocks, i, delta) {
  const j = i + delta;
  if (j < 0 || j >= blocks.length) return blocks;
  const next = blocks.slice();
  [next[i], next[j]] = [next[j], next[i]];
  return next;
}
export const editBlock = (blocks, i, value) => blocks.map((b, j) => (j === i ? { ...b, value } : b));

/** Agrega `{variable}` al final del texto indicado (o del primer bloque de texto). Devuelve el borrador nuevo. */
export function insertVariable(draft, variable, activeIndex) {
  const token = `{${variable}}`;
  let i = draft.blocks[activeIndex]?.type === 'texto' ? activeIndex : draft.blocks.findIndex((b) => b.type === 'texto');
  if (i < 0) return { ...draft, subject: `${draft.subject}${token}` };
  return { ...draft, blocks: editBlock(draft.blocks, i, `${draft.blocks[i].value}${token}`) };
}

/** Cuerpo del POST/PUT. */
export const buildTemplatePayload = (d) => ({
  kind: d.kind, name: d.name.trim(), subject: d.subject.trim(), active: d.active, default: d.default,
  blocks: d.blocks.map((b) => ({ type: b.type, value: b.type === 'texto' || b.type === 'boton' ? b.value : '' })),
});

/** La predeterminada no se desactiva (R28): primero se elige otra. Activar una predeterminada nueva la activa. */
export function toggleDefault(draft) {
  const next = !draft.default;
  return { ...draft, default: next, active: next ? true : draft.active };
}
