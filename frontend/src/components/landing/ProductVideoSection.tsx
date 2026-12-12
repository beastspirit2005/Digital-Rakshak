"use client";

import { useRef } from "react";
import { motion, useReducedMotion, useScroll, useTransform } from "framer-motion";
import { Film, Video } from "lucide-react";

interface ProductVideoSectionProps {
  /**
   * URL of the product walkthrough video. Leave undefined until the video exists:
   * the 16:9 frame then shows a neutral "coming soon" placeholder.
   * To add the video later, pass e.g. `videoSrc="/videos/walkthrough.mp4"` (and optionally `posterSrc`).
   */
  videoSrc?: string;
  posterSrc?: string;
}

/**
 * "See Digital Rakshak in Action" — product walkthrough section.
 * Background layers mirror the landing FAQ section (dark navy base, cinematic gradient, ambient glows, grid).
 */
export function ProductVideoSection({ videoSrc, posterSrc }: ProductVideoSectionProps) {
  const reduced = useReducedMotion();

  // Light→dark entry: reverse of the landing "How it works" scroll transition (same offsets, same white/#020617 pair).
  // A white veil over the dark background fades out as the section scrolls in; sqrt matches framer-motion's colour mix curve.
  const sectionRef = useRef<HTMLElement>(null);
  const { scrollYProgress } = useScroll({ target: sectionRef, offset: ["start end", "start 0.35"] });
  const veilOpacity = useTransform(scrollYProgress, (p) => Math.sqrt(1 - Math.min(Math.max(p, 0), 1)));

  return (
    <section
      ref={sectionRef}
      id="product-video"
      className="relative overflow-hidden py-20 sm:py-28 bg-[#020617] text-[#E7EEF3]"
    >
      {/* Cinematic 5-stop gradient overlay (same as FAQ section) */}
      <div
        className="absolute inset-0 pointer-events-none"
        style={{
          background: `
            linear-gradient(
              90deg,
              rgba(2,6,23,0.98) 0%,
              rgba(4,14,32,0.92) 20%,
              rgba(8,20,40,0.65) 45%,
              rgba(255,153,51,0.18) 70%,
              rgba(255,153,51,0.08) 100%
            )
          `,
        }}
      />

      {/* Ambient glows on opposite sides (same as FAQ section) */}
      <div className="absolute left-0 bottom-1/4 w-[500px] h-[500px] rounded-full bg-[radial-gradient(circle_at_center,rgba(14,165,233,0.06)_0%,transparent_70%)] pointer-events-none" />
      <div className="absolute right-0 top-1/4 w-[600px] h-[600px] rounded-full bg-[radial-gradient(circle_at_center,rgba(245,158,11,0.16)_0%,transparent_70%)] pointer-events-none mix-blend-screen" />

      {/* Cyber vector grid overlay (same as FAQ section) */}
      <div className="absolute inset-0 bg-[linear-gradient(rgba(37,53,64,0.05)_1px,transparent_1px),linear-gradient(90deg,rgba(37,53,64,0.05)_1px,transparent_1px)] bg-[size:40px_40px] pointer-events-none" />

      {/* Scroll transition veil (below content, above background layers); skipped for reduced motion */}
      {!reduced && (
        <motion.div aria-hidden="true" className="absolute inset-0 bg-white pointer-events-none" style={{ opacity: veilOpacity }} />
      )}

      <div className="relative z-10 max-w-5xl mx-auto px-6">
        {/* Section header */}
        <motion.div
          initial={reduced ? {} : { opacity: 0, y: 15 }}
          whileInView={reduced ? {} : { opacity: 1, y: 0 }}
          viewport={{ once: true, amount: 0.3 }}
          transition={{ duration: 0.5, ease: [0.16, 1, 0.3, 1] }}
          className="text-center max-w-2xl mx-auto mb-12 space-y-4"
        >
          <div className="inline-flex items-center gap-2 bg-[#17232A] border border-[#253540] px-3.5 py-1.5 rounded-full text-xs font-semibold text-[#F59E0B] tracking-wide uppercase">
            <Video className="w-3.5 h-3.5 text-[#F59E0B]" />
            Product Walkthrough
          </div>

          <h2 className="font-display font-bold text-2xl sm:text-3xl tracking-tight text-[#E7EEF3] leading-tight">
            See Digital Rakshak in Action
          </h2>

          <p className="text-sm sm:text-base text-[#A7B4BD] leading-relaxed font-sans">
            Follow a cybercrime report through the platform, from secure submission and AI-powered analysis to a
            coordinated response across police, banking and administrative authorities.
          </p>
        </motion.div>

        {/* 16:9 video frame */}
        <motion.div
          initial={reduced ? {} : { opacity: 0, y: 20 }}
          whileInView={reduced ? {} : { opacity: 1, y: 0 }}
          viewport={{ once: true, amount: 0.2 }}
          transition={{ duration: 0.55, ease: [0.16, 1, 0.3, 1] }}
          className="relative w-full aspect-video rounded-card overflow-hidden border border-[#253540] bg-[#0B1622]/80 shadow-[0_24px_60px_rgba(2,6,23,0.55)]"
        >
          {videoSrc ? (
            <video
              className="absolute inset-0 w-full h-full object-cover"
              src={videoSrc}
              poster={posterSrc}
              controls
              preload="metadata"
              playsInline
            >
              Your browser does not support embedded video.
            </video>
          ) : (
            <div
              className="absolute inset-0 flex flex-col items-center justify-center gap-3 px-6 text-center"
              role="img"
              aria-label="Product walkthrough video coming soon"
            >
              <Film className="w-12 h-12 sm:w-14 sm:h-14 text-[#A7B4BD]/70" strokeWidth={1.5} aria-hidden="true" />
              <p className="font-display font-semibold text-sm sm:text-base text-[#E7EEF3]">
                Walkthrough video coming soon
              </p>
              <p className="text-xs sm:text-sm text-[#A7B4BD] max-w-sm">
                The product demonstration will be available here.
              </p>
            </div>
          )}
        </motion.div>
      </div>
    </section>
  );
}
