import { createContext, useCallback, useContext, useState, type ReactNode } from "react";
import { AlertTriangle, CheckCircle2, Info, X } from "lucide-react";
import { clsx } from "clsx";

type ToastTone = "success" | "error" | "info";

interface Toast {
  id: number;
  message: string;
  tone: ToastTone;
}

interface ToastContextValue {
  push: (message: string, tone?: ToastTone) => void;
}

const ToastContext = createContext<ToastContextValue>({ push: () => undefined });

let nextId = 1;

const toneStyles: Record<ToastTone, { wrap: string; icon: ReactNode }> = {
  success: {
    wrap: "border-emerald-500/25 bg-emerald-950/80 text-emerald-100",
    icon: <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-400" />,
  },
  error: {
    wrap: "border-rose-500/25 bg-rose-950/80 text-rose-100",
    icon: <AlertTriangle className="h-4 w-4 shrink-0 text-rose-400" />,
  },
  info: {
    wrap: "border-sky-500/25 bg-sky-950/80 text-sky-100",
    icon: <Info className="h-4 w-4 shrink-0 text-sky-400" />,
  },
};

export function ToastProvider({ children }: { children: ReactNode }) {
  const [toasts, setToasts] = useState<Toast[]>([]);

  const remove = useCallback((id: number) => {
    setToasts((current) => current.filter((toast) => toast.id !== id));
  }, []);

  const push = useCallback(
    (message: string, tone: ToastTone = "info") => {
      const id = nextId++;
      setToasts((current) => [...current.slice(-3), { id, message, tone }]);
      window.setTimeout(() => remove(id), tone === "error" ? 8000 : 5000);
    },
    [remove],
  );

  return (
    <ToastContext.Provider value={{ push }}>
      {children}
      <div className="pointer-events-none fixed bottom-5 right-5 z-[100] flex w-[min(92vw,380px)] flex-col gap-2">
        {toasts.map((toast) => (
          <div
            key={toast.id}
            className={clsx(
              "pointer-events-auto flex items-start gap-3 rounded-xl border px-4 py-3 text-sm shadow-panel backdrop-blur-md animate-fade-up",
              toneStyles[toast.tone].wrap,
            )}
            role="status"
          >
            {toneStyles[toast.tone].icon}
            <p className="min-w-0 flex-1 leading-relaxed">{toast.message}</p>
            <button
              type="button"
              onClick={() => remove(toast.id)}
              className="rounded-md p-0.5 opacity-60 transition hover:opacity-100"
              aria-label="Dismiss notification"
            >
              <X className="h-3.5 w-3.5" />
            </button>
          </div>
        ))}
      </div>
    </ToastContext.Provider>
  );
}

export function useToast() {
  return useContext(ToastContext);
}
