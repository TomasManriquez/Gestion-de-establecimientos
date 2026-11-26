import React from 'react';
import { cn } from '@/lib/utils';
import { CARD } from './SummaryCard';

/** Vista previa del correo: asunto, Para, CC y los bloques de la plantilla. `tone` colorea el comentario (rechazo o aviso). */
export default function EmailPreview({ email, to, cc, tone = 'reject', before = null }) {
  return (
    <aside aria-label="Vista previa del correo" className="flex min-w-0 flex-[1_1_340px] flex-col gap-3.5">
      {before}
      <div className={cn(CARD, 'flex flex-col gap-2.5 p-4')}>
        <p className="break-words text-[13px] leading-relaxed text-slep-muted"><b className="text-slep-ink">Asunto </b>{email.subject}</p>
        {[['Para', to], ['CC', cc]].filter(([, list]) => list.length > 0).map(([label, list]) => (
          <div key={label} className="flex flex-wrap items-center gap-1.5">
            <b className="text-[13px] text-slep-ink">{label}</b>
            {list.map((a) => <span key={a} className="max-w-full break-all rounded-full bg-[#eef3f7] px-2.5 py-0.5 text-[12.5px] text-slep-navy">{a}</span>)}
          </div>
        ))}
        <hr className="my-0.5 border-slep-line" />
        {email.blocks.map((b, i) => (
          <div key={i}>
            {b.type === 'texto' && <p className="break-words text-[15px] leading-normal">{b.text}</p>}
            {b.type === 'medios' && (
              <ul className="flex list-disc flex-col gap-1 pl-5 text-[15px]">{b.items.map((t) => <li key={t} className="break-words">{t}</li>)}</ul>
            )}
            {b.type === 'nota' && (
              <div className={cn('min-h-[2.5rem] whitespace-pre-line break-words rounded-[10px] px-3.5 py-2.5 text-sm leading-snug', tone === 'reject' ? 'bg-rose-100 text-rose-900' : 'bg-[#eaf3fa] text-slep-navy')}>{b.text}</div>
            )}
            {b.type === 'boton' && <span className="inline-block max-w-full break-words rounded-[10px] bg-slep-blue px-5 py-3 text-[15px] font-bold text-white">{b.text}</span>}
            {b.type === 'carpeta' && <span className="break-words text-sm text-slep-blue underline">{b.text}</span>}
          </div>
        ))}
      </div>
    </aside>
  );
}
