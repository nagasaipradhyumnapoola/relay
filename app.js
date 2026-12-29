/**
 * RELAY — Minimalist Client Logic
 * Theme toggling (Dark/Light), interactive jumping logo balls, and smooth interactions
 */

(function () {
  'use strict';

  // --------------------------------------------------------------------------
  // 1. Audio Synthesis for Ball Jumps (Web Audio API)
  // --------------------------------------------------------------------------
  const AudioContext = window.AudioContext || window.webkitAudioContext;
  let audioCtx = null;

  const BALL_NOTES = {
    ballBlue: 329.63,   // E4
    ballYellow: 392.00, // G4
    ballGreen: 440.00,  // A4
    ballRed: 523.25     // C5
  };

  function playChime(freq = 440) {
    try {
      if (!audioCtx) {
        audioCtx = new AudioContext();
      }
      if (audioCtx.state === 'suspended') {
        audioCtx.resume();
      }
      const osc = audioCtx.createOscillator();
      const gain = audioCtx.createGain();

      osc.type = 'sine';
      osc.frequency.setValueAtTime(freq, audioCtx.currentTime);

      gain.gain.setValueAtTime(0.08, audioCtx.currentTime);
      gain.gain.exponentialRampToValueAtTime(0.001, audioCtx.currentTime + 0.25);

      osc.connect(gain);
      gain.connect(audioCtx.destination);

      osc.start();
      osc.stop(audioCtx.currentTime + 0.26);
    } catch (e) {
      // Audio autoplay restrictions or headless browsers
    }
  }

  // --------------------------------------------------------------------------
  // 2. Interactive Jumping Logo Balls
  // --------------------------------------------------------------------------
  const ballIds = ['ballBlue', 'ballYellow', 'ballGreen', 'ballRed'];

  function triggerBallJump(ballElement, freq) {
    if (!ballElement) return;
    ballElement.classList.remove('jumping');
    // Force reflow
    void ballElement.offsetWidth;
    ballElement.classList.add('jumping');
    playChime(freq);
    setTimeout(() => {
      ballElement.classList.remove('jumping');
    }, 600);
  }

  ballIds.forEach((id) => {
    const el = document.getElementById(id);
    if (!el) return;

    el.addEventListener('mouseenter', () => {
      triggerBallJump(el, BALL_NOTES[id]);
    });

    el.addEventListener('click', (e) => {
      e.preventDefault();
      e.stopPropagation();
      triggerBallJump(el, BALL_NOTES[id]);
    });

    el.addEventListener('keydown', (e) => {
      if (e.key === 'Enter' || e.key === ' ') {
        e.preventDefault();
        triggerBallJump(el, BALL_NOTES[id]);
      }
    });
  });

  // Wave jump when hovering the whole logo
  const logo = document.getElementById('logoInteractive');
  if (logo) {
    logo.addEventListener('click', (e) => {
      // Cascade jump all 4 balls sequentially
      ballIds.forEach((id, idx) => {
        setTimeout(() => {
          const el = document.getElementById(id);
          triggerBallJump(el, BALL_NOTES[id]);
        }, idx * 70);
      });
    });
  }

  // --------------------------------------------------------------------------
  // 3. Theme Toggle (Dark & Light Mode)
  // --------------------------------------------------------------------------
  const themeToggle = document.getElementById('themeToggle');
  const storedTheme = localStorage.getItem('relay_theme');
  const systemPrefersDark = window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches;

  let currentTheme = storedTheme || (systemPrefersDark ? 'dark' : 'light');
  document.documentElement.setAttribute('data-theme', currentTheme);

  if (themeToggle) {
    themeToggle.addEventListener('click', () => {
      currentTheme = currentTheme === 'dark' ? 'light' : 'dark';
      document.documentElement.setAttribute('data-theme', currentTheme);
      localStorage.setItem('relay_theme', currentTheme);
    });
  }

  // --------------------------------------------------------------------------
  // 4. Interactive Commands: Click to Copy
  // --------------------------------------------------------------------------
  const commandCards = document.querySelectorAll('.command-card');
  commandCards.forEach((card) => {
    card.addEventListener('click', () => {
      const voiceTextEl = card.querySelector('.cmd-voice');
      if (!voiceTextEl) return;
      const text = voiceTextEl.textContent.replace(/["']/g, '').trim();

      navigator.clipboard.writeText(text).then(() => {
        const catEl = card.querySelector('.cmd-category');
        if (catEl) {
          const original = catEl.textContent;
          catEl.textContent = '✓ Copied to clipboard!';
          catEl.style.color = '#00c853';
          setTimeout(() => {
            catEl.textContent = original;
            catEl.style.color = '';
          }, 1600);
        }
      }).catch(() => {});
    });
  });

  // --------------------------------------------------------------------------
  // 5. Active Navigation Spy on Scroll
  // --------------------------------------------------------------------------
  const sections = document.querySelectorAll('.screen-section');
  const navItems = document.querySelectorAll('.nav-menu .nav-item');

  function updateActiveNav() {
    let activeId = '';
    const scrollY = window.pageYOffset || document.documentElement.scrollTop;

    sections.forEach((sec) => {
      const top = sec.offsetTop - 120;
      const height = sec.offsetHeight;
      if (scrollY >= top && scrollY < top + height) {
        activeId = sec.getAttribute('id');
      }
    });

    navItems.forEach((link) => {
      link.classList.remove('active');
      if (activeId && link.getAttribute('href') === '#' + activeId) {
        link.classList.add('active');
      }
    });
  }

  window.addEventListener('scroll', updateActiveNav, { passive: true });
  updateActiveNav();


  // Never direct macOS users to a Windows executable. Resolve Mac assets
  // only from actual, public, non-draft GitHub releases; no guessed downloads.
  const releasesPage = 'https://github.com/nagasaipradhyumnapoola/relay/releases';
  const macPlatform = /Mac/.test(navigator.userAgentData?.platform || navigator.platform || '');
  if (macPlatform) {
    document.querySelectorAll('[data-platform-download="recommended"]').forEach(link => {
      link.href = '#download';
      link.setAttribute('aria-label', 'Choose your Mac installer');
    });
  }
  const macAssets = [
    ['downloadMacArm', 'Relay-Mac-Apple-Silicon.dmg'],
    ['downloadMacIntel', 'Relay-Mac-Intel.dmg']
  ];
  fetch('https://api.github.com/repos/nagasaipradhyumnapoola/relay/releases?per_page=20', {headers: {Accept: 'application/vnd.github+json'}})
    .then(r => { if (!r.ok) throw Error('Release listing unavailable'); return r.json(); })
    .then(releases => {
      let available = 0;
      // Release API ordering can differ from semantic version order (e.g.
      // a re-published older tag). Prefer the newest verified version for
      // each platform, with the standard installer ahead of an alternate.
      const versionOf = tag => {
        const m = String(tag || '').match(/(?:^|-)v(\d+)\.(\d+)\.(\d+)(?:-|$)/);
        return m ? m.slice(1,4).map(Number) : [0,0,0];
      };
      const ranked = releases.filter(r => !r.draft && !r.prerelease).sort((a,b) => {
        const av = versionOf(a.tag_name), bv = versionOf(b.tag_name);
        for (let i = 0; i < 3; i++) if (av[i] !== bv[i]) return bv[i] - av[i];
        return Number(/alternate/.test(a.tag_name)) - Number(/alternate/.test(b.tag_name));
      });
      macAssets.forEach(([id, name]) => {
        const asset = ranked.flatMap(r => r.assets || []).find(a => a.name === name && a.state === 'uploaded' && a.size > 0);
        const button = document.getElementById(id);
        if (asset && button && asset.browser_download_url.startsWith(releasesPage + '/download/')) {
          button.href = asset.browser_download_url;
          available++;
        }
      });
      const status = document.getElementById('mac-release-status');
      if (status && available === 2) status.textContent = 'Apple Silicon and Intel installers available.';
    }).catch(() => {});
})();
