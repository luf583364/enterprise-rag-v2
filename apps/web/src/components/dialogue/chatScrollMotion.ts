// One writer per viewport. Wheel input owns its destination until it settles
// or is interrupted. Streaming only retargets an existing follow animation.
export function createChatScrollMotion() {
  let frame = 0;
  let previous = 0;
  let position = 0;
  let velocity = 0;
  let target = 0;
  let wheel = false;

  function stop() {
    if (frame) cancelAnimationFrame(frame);
    frame = previous = velocity = 0;
    wheel = false;
  }

  function move(el: HTMLElement, destination: number, byWheel: boolean) {
    target = Math.max(0, Math.min(destination, el.scrollHeight - el.clientHeight));
    if (frame && wheel === byWheel) return;
    stop();
    wheel = byWheel;
    position = el.scrollTop;

    function tick(now: number) {
      const dt = previous ? Math.min(50, now - previous) : 16;
      previous = now;
      const gap = target - position;
      if (wheel) {
        position += gap * (1 - Math.exp(-dt / 135));
      } else {
        // Damped spring, integrated in small steps even on slow frames.
        const omega = 0.8 / 52;
        for (let t = 0; t < dt; t += 4) {
          const step = Math.min(4, dt - t);
          velocity += step * (omega ** 2 * (target - position) - 2.3 * omega * velocity);
          position += velocity * step;
        }
      }
      if (Math.abs(position - target) < 0.65 || (target - position) * gap <= 0) {
        el.scrollTop = target;
        stop();
        return;
      }
      el.scrollTop = position;
      frame = requestAnimationFrame(tick);
    }
    frame = requestAnimationFrame(tick);
  }

  return {
    stop,
    get following() { return Boolean(frame) && !wheel; },
    follow(el: HTMLElement) { move(el, el.scrollHeight - el.clientHeight, false); },
    scrollBy(el: HTMLElement, delta: number) {
      const sameDirection = wheel && Math.sign(target - position) === Math.sign(delta);
      move(el, (sameDirection ? target : el.scrollTop) + delta, true);
    },
  };
}
