import React from 'react';
import { Check } from 'lucide-react';
import { cn } from '@/lib/utils';

/**
 * Un paso del formulario progresivo: nodo numerado sobre una línea punteada que se llena al completarlo, y una gota
 * que cae por ella cuando aparece el siguiente. El contenido se abre con una transición de altura; mientras está
 * oculto queda `inert` (fuera del orden de tabulación y de los lectores). Con movimiento reducido no se anima.
 */
export default function Step({ index, title, aside, visible, done, nextVisible, last = false, children }) {
  const titleId = `step-${index}-title`;
  return (
    <section aria-labelledby={titleId} aria-hidden={!visible} {...(visible ? {} : { inert: '' })}
      className={cn('grid transition-[grid-template-rows,opacity] duration-700 ease-out motion-reduce:transition-none', visible ? 'grid-rows-[1fr] opacity-100' : 'grid-rows-[0fr] opacity-0')}>
      <div className="min-h-0 overflow-hidden">
        <div className="flex gap-4">
          <div className="relative w-7 flex-none" aria-hidden="true">
            <span className={cn('relative z-10 grid size-7 place-items-center rounded-full text-[13px] font-bold text-white transition-colors duration-500 motion-reduce:transition-none', done ? 'bg-success' : 'bg-slep-blue')}>
              {done ? <Check className="size-4" strokeWidth={3} /> : index}
            </span>
            {!last && (
              <>
                <span className="absolute bottom-0 left-[13px] top-[34px] border-l-2 border-dotted border-[#c3d9e8]" />
                <span className="absolute bottom-0 left-[13px] top-[34px] border-l-2 border-dotted border-slep-blue transition-[clip-path] duration-700 ease-out motion-reduce:transition-none"
                  style={{ clipPath: done ? 'inset(0 0 0 0)' : 'inset(0 0 100% 0)' }} />
                {nextVisible && <span className="absolute left-[9px] top-[34px] size-2.5 animate-rem-drop rounded-full bg-slep-blue motion-reduce:animate-none" />}
              </>
            )}
          </div>
          <div className={cn('flex min-w-0 flex-1 flex-col gap-3', last ? 'pb-2' : 'pb-6')}>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h2 id={titleId} className="text-[17px] font-bold leading-snug text-slep-ink">{title}</h2>
              {aside}
            </div>
            {children}
          </div>
        </div>
      </div>
    </section>
  );
}
