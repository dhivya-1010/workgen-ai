import { useEffect, useRef, useState } from "react";
import {
  confirmVazAction,
  getSharedVazSessionId,
  getVazSession,
  sendVazCommand,
} from "../services/api";

const CONFIRM_RE = /\b(yes|proceed|confirm|go ahead|do it|approve)\b/i;
const REJECT_RE = /\b(no|cancel|stop|abort|don't do that|reject)\b/i;

const SpeechRecognitionCtor =
  typeof window !== "undefined"
    ? window.SpeechRecognition || window.webkitSpeechRecognition
    : null;

export default function VaxChatWidget({ theme = "dark" }) {
  const dark = theme === "dark";
  const [isOpen, setIsOpen] = useState(false);
  const [messages, setMessages] = useState([
    {
      id: "welcome",
      role: "assistant",
      content:
        "Hello! I'm VAX, your AI Desktop Assistant. Ask me anything about your tasks, emails, meetings, or research.",
      time: new Date().toLocaleTimeString([], {
        hour: "2-digit",
        minute: "2-digit",
      }),
    },
  ]);
  const [input, setInput] = useState("");
  const [isGenerating, setIsGenerating] = useState(false);
  const [error, setError] = useState(null);
  const [isListening, setIsListening] = useState(false);
  const [isMuted, setIsMuted] = useState(false);
  const [awaitingConfirmation, setAwaitingConfirmation] = useState(false);
  const sessionIdRef = useRef(getSharedVazSessionId());

  const speakReply = (text) => {
    if (isMuted || !text || typeof window === "undefined" || !window.speechSynthesis) return;
    try {
      window.speechSynthesis.cancel();
      const utterance = new SpeechSynthesisUtterance(text);
      utterance.lang = "en-US";
      window.speechSynthesis.speak(utterance);
    } catch {
      // ignore TTS errors
    }
  };

  const messagesEndRef = useRef(null);
  const inputRef = useRef(null);
  const recognitionRef = useRef(null);

  // Auto-scroll to bottom of conversation
  const scrollToBottom = () => {
    messagesEndRef.current?.scrollIntoView({ behavior: "smooth" });
  };

  useEffect(() => {
    if (isOpen) {
      scrollToBottom();
      setTimeout(() => {
        inputRef.current?.focus();
      }, 150);
      getVazSession(sessionIdRef.current)
        .then((sess) => {
          if (sess?.history?.length) {
            setMessages(
              sess.history.map((m, idx) => ({
                id: `hist-${idx}`,
                role: m.role,
                content: m.content,
                time: "",
              }))
            );
            setAwaitingConfirmation(sess.state === "awaiting_confirmation");
          }
        })
        .catch(() => {
          // Session may not exist yet on backend; ignore
        });
    } else {
      try {
        recognitionRef.current?.stop();
      } catch {
        // ignore
      }
      setIsListening(false);
      window.speechSynthesis?.cancel?.();
    }
  }, [isOpen]);

  // Voice recognition cleanup on unmount
  useEffect(() => {
    return () => {
      if (recognitionRef.current) {
        try {
          recognitionRef.current.abort();
        } catch {
          // ignore
        }
      }
    };
  }, []);

  const toggleVoiceInput = () => {
    if (!SpeechRecognitionCtor) {
      setError("Speech recognition is not supported in this browser.");
      return;
    }

    if (isListening) {
      try {
        recognitionRef.current?.stop();
      } catch {
        // ignore
      }
      setIsListening(false);
      return;
    }

    try {
      const recognition = new SpeechRecognitionCtor();
      recognition.lang = "en-US";
      recognition.interimResults = false;
      recognition.maxAlternatives = 1;

      recognition.onstart = () => {
        setIsListening(true);
        setError(null);
      };

      recognition.onresult = (event) => {
        const transcript = event.results?.[0]?.[0]?.transcript || "";
        if (transcript) {
          setInput((prev) => (prev ? `${prev} ${transcript}` : transcript));
        }
      };

      recognition.onerror = (event) => {
        console.warn("Speech recognition error:", event.error);
        setIsListening(false);
        if (event.error !== "no-speech" && event.error !== "aborted") {
          setError(`Voice input error: ${event.error}`);
        }
      };

      recognition.onend = () => {
        setIsListening(false);
      };

      recognitionRef.current = recognition;
      recognition.start();
    } catch (err) {
      console.error("Failed to start voice recognition:", err);
      setIsListening(false);
      setError("Could not access microphone.");
    }
  };

  const handleSendMessage = async (overrideText) => {
    const text = (overrideText !== undefined ? overrideText : input).trim();
    if (!text || isGenerating) return;

    if (isListening) {
      try {
        recognitionRef.current?.stop();
      } catch {
        // ignore
      }
      setIsListening(false);
    }

    const userMessage = {
      id: `u-${Date.now()}`,
      role: "user",
      content: text,
      time: new Date().toLocaleTimeString([], {
        hour: "2-digit",
        minute: "2-digit",
      }),
    };

    const nextMessages = [...messages, userMessage];
    setMessages(nextMessages);
    setInput("");
    setError(null);
    setIsGenerating(true);

    try {
      let response;
      if (awaitingConfirmation && CONFIRM_RE.test(text)) {
        response = await confirmVazAction(sessionIdRef.current, true);
      } else if (awaitingConfirmation && REJECT_RE.test(text)) {
        response = await confirmVazAction(sessionIdRef.current, false);
      } else {
        response = await sendVazCommand(text, sessionIdRef.current);
      }

      setAwaitingConfirmation(response?.state === "awaiting_confirmation");
      const reply = response?.reply || response?.message || "I'm here to help!";

      const aiMessage = {
        id: `a-${Date.now()}`,
        role: "assistant",
        content: reply,
        time: new Date().toLocaleTimeString([], {
          hour: "2-digit",
          minute: "2-digit",
        }),
      };

      setMessages((prev) => [...prev, aiMessage]);
      speakReply(reply);
    } catch (err) {
      console.error("VAX Chat error:", err);
      setError(
        err?.message || "Failed to get a response from VAX. Please try again."
      );
    } finally {
      setIsGenerating(false);
    }
  };

  const handleKeyDown = (e) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      handleSendMessage();
    }
  };

  const handleClearChat = (e) => {
    e.stopPropagation();
    setMessages([
      {
        id: `welcome-${Date.now()}`,
        role: "assistant",
        content: "Chat cleared. What can I assist you with now?",
        time: new Date().toLocaleTimeString([], {
          hour: "2-digit",
          minute: "2-digit",
        }),
      },
    ]);
    setError(null);
  };

  return (
    <aside
      aria-label="VAX Assistant Widget"
      className="fixed bottom-6 right-6 z-50 flex flex-col items-end pointer-events-none"
    >
      {/* Compact Chat Panel */}
      {isOpen && (
        <section
          aria-label="VAX AI Chat Window"
          onClick={(e) => e.stopPropagation()}
          className={`pointer-events-auto mb-3 flex flex-col w-[calc(100vw-2rem)] sm:w-[380px] h-[540px] max-h-[80vh] rounded-3xl border shadow-2xl backdrop-blur-2xl transition-all duration-300 overflow-hidden ${
            dark
              ? "bg-slate-950/95 border-cyan-500/30 text-slate-100 shadow-[0_12px_48px_rgba(6,182,212,0.18)] ring-1 ring-white/10"
              : "bg-[#FAF8F5]/98 border-[#D3CBB8] text-[#23201C] shadow-[0_12px_48px_rgba(47,93,80,0.15)] ring-1 ring-[#D3CBB8]/40"
          }`}
          style={{
            animation: "vax-slide-up 0.28s cubic-bezier(0.16, 1, 0.3, 1) forwards",
          }}
        >
          {/* Header */}
          <header
            className={`flex items-center justify-between px-4 py-3.5 border-b select-none ${
              dark
                ? "bg-slate-900/90 border-white/10"
                : "bg-[#F3EFE4] border-[#D3CBB8]"
            }`}
          >
            <div className="flex items-center gap-3">
              {/* Mini AI Orb Badge */}
              <div className="relative flex items-center justify-center w-8 h-8 rounded-full">
                <div className="absolute inset-0 rounded-full bg-gradient-to-tr from-cyan-400 to-blue-600 blur-[2px] opacity-75 animate-pulse" />
                <div
                  className={`relative flex items-center justify-center w-7 h-7 rounded-full border shadow-inner ${
                    dark
                      ? "bg-slate-950 border-cyan-400/60"
                      : "bg-[#2f5d50] border-cyan-300"
                  }`}
                >
                  <span className="text-[11px] font-extrabold tracking-tighter text-cyan-300">
                    VAX
                  </span>
                </div>
                <span className="absolute bottom-0 right-0 w-2 h-2 rounded-full bg-emerald-400 ring-2 ring-slate-950" />
              </div>

              <div>
                <div className="flex items-center gap-1.5">
                  <h3 className="text-sm font-semibold tracking-wide">VAX</h3>
                  <span
                    className={`text-[10px] font-medium px-1.5 py-0.5 rounded-full ${
                      dark
                        ? "bg-cyan-500/10 text-cyan-400 border border-cyan-500/20"
                        : "bg-[#2f5d50]/10 text-[#2f5d50] border border-[#2f5d50]/20"
                    }`}
                  >
                    AI
                  </span>
                </div>
                <p
                  className={`text-[11px] leading-tight ${
                    dark ? "text-slate-400" : "text-[#736B63]"
                  }`}
                >
                  Your AI Desktop Assistant
                </p>
              </div>
            </div>

            {/* Header Controls */}
            <div className="flex items-center gap-1">
              <button
                type="button"
                onClick={() => {
                  const next = !isMuted;
                  setIsMuted(next);
                  if (next) window.speechSynthesis?.cancel?.();
                }}
                title={isMuted ? "Unmute voice replies" : "Mute voice replies"}
                className={`p-1.5 rounded-lg text-xs transition-colors ${
                  dark
                    ? "text-slate-400 hover:text-slate-200 hover:bg-white/10"
                    : "text-stone-500 hover:text-stone-800 hover:bg-black/5"
                }`}
              >
                <span className="sr-only">{isMuted ? "Unmute" : "Mute"}</span>
                {isMuted ? "🔇" : "🔊"}
              </button>
              <button
                type="button"
                onClick={handleClearChat}
                title="Clear conversation"
                className={`p-1.5 rounded-lg text-xs transition-colors ${
                  dark
                    ? "text-slate-400 hover:text-slate-200 hover:bg-white/10"
                    : "text-stone-500 hover:text-stone-800 hover:bg-black/5"
                }`}
              >
                <span className="sr-only">Clear chat</span>
                🧹
              </button>
              <button
                type="button"
                onClick={() => setIsOpen(false)}
                title="Minimize chat"
                className={`p-1.5 rounded-lg text-xs font-bold transition-colors ${
                  dark
                    ? "text-slate-400 hover:text-slate-200 hover:bg-white/10"
                    : "text-stone-500 hover:text-stone-800 hover:bg-black/5"
                }`}
              >
                <span className="sr-only">Minimize</span>
                —
              </button>
              <button
                type="button"
                onClick={() => setIsOpen(false)}
                title="Close chat"
                className={`p-1.5 rounded-lg text-xs font-bold transition-colors ${
                  dark
                    ? "text-slate-400 hover:text-rose-400 hover:bg-rose-500/10"
                    : "text-stone-500 hover:text-rose-700 hover:bg-rose-100/50"
                }`}
              >
                <span className="sr-only">Close</span>
                ✕
              </button>
            </div>
          </header>

          {/* Conversation Area */}
          <div
            className={`flex-1 overflow-y-auto overscroll-contain p-4 space-y-3.5 text-xs sm:text-sm ${
              dark ? "bg-slate-950/50" : "bg-white/40"
            }`}
            style={{ scrollbarWidth: "thin" }}
          >
            {messages.map((msg) => {
              const isUser = msg.role === "user";
              return (
                <div
                  key={msg.id}
                  className={`flex flex-col ${
                    isUser ? "items-end" : "items-start"
                  }`}
                >
                  <div className="flex items-center gap-1.5 mb-1 px-1">
                    <span
                      className={`text-[10px] font-semibold uppercase tracking-wider ${
                        isUser
                          ? dark
                            ? "text-cyan-400"
                            : "text-[#2f5d50]"
                          : dark
                            ? "text-amber-300"
                            : "text-[#b65c38]"
                      }`}
                    >
                      {isUser ? "You" : "VAX"}
                    </span>
                    {msg.time && (
                      <span
                        className={`text-[9px] ${
                          dark ? "text-slate-500" : "text-stone-400"
                        }`}
                      >
                        {msg.time}
                      </span>
                    )}
                  </div>

                  <div
                    className={`max-w-[85%] rounded-2xl px-3.5 py-2.5 leading-relaxed whitespace-pre-wrap break-words shadow-sm ${
                      isUser
                        ? dark
                          ? "bg-gradient-to-r from-sky-500/25 to-cyan-500/25 text-sky-100 border border-cyan-400/30 rounded-tr-sm"
                          : "bg-[#2f5d50]/15 text-[#23201C] border border-[#2f5d50]/25 rounded-tr-sm"
                        : dark
                          ? "bg-slate-900/90 text-slate-200 border border-white/10 rounded-tl-sm shadow-sm"
                          : "bg-[#FAF8F5] text-[#23201C] border border-[#D3CBB8] rounded-tl-sm shadow-sm"
                    }`}
                  >
                    {msg.content}
                  </div>
                </div>
              );
            })}

            {/* Loading Indicator */}
            {isGenerating && (
              <div className="flex flex-col items-start">
                <div className="flex items-center gap-1.5 mb-1 px-1">
                  <span
                    className={`text-[10px] font-semibold uppercase tracking-wider ${
                      dark ? "text-amber-300" : "text-[#b65c38]"
                    }`}
                  >
                    VAX
                  </span>
                  <span
                    className={`text-[9px] ${
                      dark ? "text-slate-500" : "text-stone-400"
                    }`}
                  >
                    thinking...
                  </span>
                </div>
                <div
                  className={`inline-flex items-center gap-2.5 rounded-2xl px-3.5 py-2 border shadow-sm ${
                    dark
                      ? "border-white/10 bg-slate-900/90 text-slate-300"
                      : "border-[#D3CBB8] bg-[#FAF8F5] text-stone-700"
                  }`}
                >
                  <span className="flex items-center gap-1">
                    <span className="h-1.5 w-1.5 rounded-full bg-cyan-400 animate-bounce" />
                    <span
                      className="h-1.5 w-1.5 rounded-full bg-sky-400 animate-bounce"
                      style={{ animationDelay: "150ms" }}
                    />
                    <span
                      className="h-1.5 w-1.5 rounded-full bg-blue-400 animate-bounce"
                      style={{ animationDelay: "300ms" }}
                    />
                  </span>
                  <span className="text-[11px] font-medium">
                    VAX is generating a response...
                  </span>
                </div>
              </div>
            )}

            {/* Error Message */}
            {error && (
              <div
                className={`rounded-2xl px-3.5 py-2 text-xs flex items-center justify-between border ${
                  dark
                    ? "border-rose-500/30 bg-rose-500/10 text-rose-300"
                    : "border-rose-300 bg-rose-50 text-rose-800"
                }`}
              >
                <div className="flex items-center gap-1.5">
                  <span aria-hidden="true">⚠️</span>
                  <span className="line-clamp-2">{error}</span>
                </div>
                <button
                  type="button"
                  onClick={() => setError(null)}
                  className="ml-2 underline text-[10px] font-semibold hover:opacity-80"
                >
                  Dismiss
                </button>
              </div>
            )}

            <div ref={messagesEndRef} />
          </div>

          {/* Quick Prompts (visible if conversation is short) */}
          {messages.length <= 2 && !isGenerating && (
            <div
              className={`px-3 py-1.5 flex gap-1.5 overflow-x-auto text-[11px] border-t ${
                dark
                  ? "bg-slate-900/50 border-white/5"
                  : "bg-[#F3EFE4]/60 border-[#D3CBB8]/60"
              }`}
            >
              {[
                "What tasks are pending?",
                "Summarize meetings",
                "What can you do?",
              ].map((chip) => (
                <button
                  key={chip}
                  type="button"
                  onClick={() => handleSendMessage(chip)}
                  className={`whitespace-nowrap px-2.5 py-1 rounded-full border transition-all text-[11px] ${
                    dark
                      ? "border-white/10 bg-white/5 text-slate-300 hover:bg-cyan-500/10 hover:border-cyan-400/30 hover:text-cyan-300"
                      : "border-[#D3CBB8] bg-[#FAF8F5] text-stone-600 hover:bg-[#F3EFE4] hover:text-[#2f5d50]"
                  }`}
                >
                  {chip}
                </button>
              ))}
            </div>
          )}

          {/* Message Input Bar */}
          <footer
            className={`p-3 border-t ${
              dark
                ? "bg-slate-900/90 border-white/10"
                : "bg-[#FAF8F5] border-[#D3CBB8]"
            }`}
          >
            <form
              onSubmit={(e) => {
                e.preventDefault();
                handleSendMessage();
              }}
              className="flex items-center gap-2"
            >
              {/* Voice Input Button */}
              <button
                type="button"
                onClick={toggleVoiceInput}
                title={
                  isListening
                    ? "Listening... Click to stop"
                    : "Speak with VAX (Voice Input)"
                }
                className={`relative flex items-center justify-center w-9 h-9 rounded-xl border transition-all ${
                  isListening
                    ? "border-rose-400 bg-rose-500/20 text-rose-300 shadow-[0_0_12px_rgba(244,63,94,0.5)] animate-pulse"
                    : dark
                      ? "border-white/10 bg-white/5 text-slate-300 hover:bg-white/10 hover:text-cyan-300"
                      : "border-[#D3CBB8] bg-white text-stone-600 hover:bg-stone-100 hover:text-[#2f5d50]"
                }`}
              >
                <span className="sr-only">
                  {isListening ? "Stop voice input" : "Voice input"}
                </span>
                {isListening ? (
                  <span className="flex items-center justify-center">
                    <span className="absolute w-7 h-7 rounded-full bg-rose-500/20 animate-ping" />
                    🎙️
                  </span>
                ) : (
                  <span>🎙️</span>
                )}
              </button>

              {/* Text Input */}
              <div
                className={`relative flex-1 flex items-center rounded-xl border px-3 py-1 transition-all focus-within:ring-2 ${
                  dark
                    ? "border-white/10 bg-slate-950/80 focus-within:border-cyan-400/50 focus-within:ring-cyan-400/20"
                    : "border-[#D3CBB8] bg-white focus-within:border-[#2f5d50]/60 focus-within:ring-[#2f5d50]/20"
                }`}
              >
                <input
                  ref={inputRef}
                  type="text"
                  value={input}
                  onChange={(e) => setInput(e.target.value)}
                  onKeyDown={handleKeyDown}
                  placeholder="Ask VAX anything..."
                  disabled={isGenerating}
                  className={`w-full bg-transparent py-1.5 text-xs sm:text-sm outline-none placeholder:text-opacity-60 ${
                    dark
                      ? "text-slate-100 placeholder:text-slate-400"
                      : "text-[#23201C] placeholder:text-stone-400"
                  }`}
                />
                {input && !isGenerating && (
                  <button
                    type="button"
                    onClick={() => setInput("")}
                    aria-label="Clear input"
                    className={`text-xs px-1.5 py-0.5 rounded-full opacity-60 hover:opacity-100 ${
                      dark
                        ? "text-slate-400 hover:text-slate-200"
                        : "text-stone-500 hover:text-stone-800"
                    }`}
                  >
                    ✕
                  </button>
                )}
              </div>

              {/* Send Button */}
              <button
                type="submit"
                disabled={!input.trim() || isGenerating}
                aria-label="Send message"
                className={`flex items-center justify-center w-9 h-9 rounded-xl font-semibold transition-all shadow-md active:scale-95 disabled:opacity-40 disabled:cursor-not-allowed disabled:active:scale-100 ${
                  dark
                    ? "bg-gradient-to-r from-cyan-500 to-blue-600 text-slate-950 hover:from-cyan-400 hover:to-blue-500 shadow-[0_0_16px_rgba(6,182,212,0.35)]"
                    : "bg-[#2f5d50] hover:bg-[#23473d] text-[#f3efe4]"
                }`}
              >
                <span className="text-xs">➤</span>
              </button>
            </form>
          </footer>
        </section>
      )}

      {/* Circular Floating Action Button */}
      <button
        type="button"
        onClick={() => setIsOpen((prev) => !prev)}
        aria-label={isOpen ? "Close VAX Chat" : "Open VAX AI Assistant"}
        aria-expanded={isOpen}
        title={isOpen ? "Close VAX Assistant" : "Open VAX Assistant"}
        className={`pointer-events-auto relative flex items-center justify-center w-14 h-14 sm:w-16 sm:h-16 rounded-full border shadow-2xl transition-all duration-300 hover:scale-105 active:scale-95 cursor-pointer ${
          isOpen
            ? dark
              ? "bg-slate-900 border-cyan-400/60 shadow-[0_0_24px_rgba(6,182,212,0.45)] text-cyan-300"
              : "bg-[#2f5d50] border-[#2f5d50] text-[#f3efe4] shadow-[0_0_20px_rgba(47,93,80,0.35)]"
            : dark
              ? "bg-slate-950 border-cyan-500/40 shadow-[0_0_28px_rgba(56,189,248,0.4)] text-cyan-300 hover:shadow-[0_0_36px_rgba(56,189,248,0.65)] hover:border-cyan-400"
              : "bg-[#2f5d50] border-[#D3CBB8] shadow-[0_0_24px_rgba(47,93,80,0.35)] text-[#f3efe4] hover:bg-[#254b40]"
        }`}
      >
        {/* Pulsing Outer Glow Ring */}
        <span
          className={`absolute -inset-1 rounded-full blur-[6px] opacity-40 transition-opacity duration-300 pointer-events-none ${
            dark ? "bg-cyan-400 animate-pulse" : "bg-[#2f5d50] opacity-30"
          }`}
        />

        {isOpen ? (
          <span className="text-lg font-bold select-none">✕</span>
        ) : (
          <div className="relative flex flex-col items-center justify-center">
            {/* Glowing Core & Ring */}
            <div className="relative flex items-center justify-center w-8 h-8 rounded-full">
              <div className="absolute inset-0 rounded-full bg-gradient-to-tr from-cyan-400 via-blue-500 to-indigo-500 opacity-80 blur-[2px]" />
              <div
                className={`relative flex items-center justify-center w-7 h-7 rounded-full border ${
                  dark
                    ? "bg-slate-950 border-cyan-300/60"
                    : "bg-[#23473d] border-cyan-300/80"
                }`}
              >
                <span className="text-[10px] font-black tracking-tight text-cyan-300">
                  VAX
                </span>
              </div>
            </div>
            {/* Active Status Pip */}
            <span className="absolute -top-1 -right-1 w-2.5 h-2.5 rounded-full bg-cyan-400 border-2 border-slate-950 shadow-[0_0_8px_rgba(34,211,238,0.9)]" />
          </div>
        )}
      </button>
    </aside>
  );
}
