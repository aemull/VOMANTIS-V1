document.addEventListener('DOMContentLoaded', () => {
  document.querySelectorAll('img[src]').forEach(img => {
    if (img.complete) return;
    img.classList.add('image-loading');
    const ready = () => img.classList.remove('image-loading');
    img.addEventListener('load', ready, { once: true });
    img.addEventListener('error', ready, { once: true });
  });
  document.querySelectorAll('img[data-fallback-src]').forEach(img => {
    const fallback = () => {
      if (!img.dataset.fallbackSrc) return;
      img.src = img.dataset.fallbackSrc;
      img.alt = `Foto belum tersedia: ${img.alt}`;
      delete img.dataset.fallbackSrc;
    };
    img.addEventListener('error', fallback, { once: true });
    if (img.complete && img.naturalWidth === 0) fallback();
  });
  const menu = document.querySelector('#menu-toggle');
  const sidebar = document.querySelector('#app-sidebar');
  const shell = document.querySelector('.app-shell');
  const appBody = document.querySelector('.app-body');
  const closeButton = sidebar?.querySelector('.sidebar-close');
  const mobileLayout = window.matchMedia('(max-width: 960px)');
  const preferenceKey = 'vomantis.desktopSidebar';
  let desktopExpanded = true;
  const setMenu = expanded => {
    shell.dataset.menu = expanded ? 'open' : 'closed';
    menu.setAttribute('aria-expanded', String(expanded));
    menu.setAttribute('aria-label', expanded ? 'Tutup menu' : 'Buka menu');
    sidebar.inert = !expanded;
    appBody.inert = mobileLayout.matches && expanded;
  };
  const closeMobileMenu = () => {
    if (!mobileLayout.matches || !shell || shell.dataset.menu !== 'open') return;
    setMenu(false);
    menu.focus({ preventScroll: true });
  };
  if (menu && sidebar) {
    const applyLayout = () => {
      const hadSidebarFocus = sidebar.contains(document.activeElement);
      setMenu(!mobileLayout.matches && desktopExpanded);
      if (sidebar.inert && hadSidebarFocus) menu.focus({ preventScroll: true });
    };
    const restoreMenu = () => {
      try {
        const stored = localStorage.getItem(preferenceKey);
        if (stored !== null) desktopExpanded = stored !== 'closed';
      } catch { /* Use the in-memory preference when storage is unavailable. */ }
      applyLayout();
    };
    restoreMenu();
    menu.addEventListener('click', () => {
      const expanded = shell.dataset.menu !== 'open';
      setMenu(expanded);
      if (mobileLayout.matches) {
        if (expanded) closeButton.focus({ preventScroll: true });
      } else {
        desktopExpanded = expanded;
        try { localStorage.setItem(preferenceKey, shell.dataset.menu); } catch { /* Storage is optional. */ }
      }
    });
    closeButton.addEventListener('click', closeMobileMenu);
    document.querySelector('.menu-backdrop').addEventListener('click', closeMobileMenu);
    document.addEventListener('keydown', event => { if (event.key === 'Escape') closeMobileMenu(); });
    mobileLayout.addEventListener('change', applyLayout);
    window.addEventListener('pageshow', event => { if (event.persisted) restoreMenu(); });
  }
  const gallery = document.querySelector('.gallery-dialog');
  const photos = [...document.querySelectorAll('[data-gallery-photo]')];
  if (gallery && typeof gallery.showModal === 'function' && photos.length) {
    let current = 0;
    const showPhoto = index => {
      current = (index + photos.length) % photos.length;
      const photo = photos[current];
      const preview = gallery.querySelector('[data-gallery-image]');
      preview.src = photo.href;
      preview.alt = photo.querySelector('img').alt;
      const caption = gallery.querySelector('[data-gallery-caption]');
      if (caption) caption.textContent = preview.alt;
      gallery.querySelector('[data-gallery-counter]').textContent = `${current + 1} / ${photos.length}`;
    };
    photos.forEach((photo, index) => photo.addEventListener('click', event => {
      if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
      event.preventDefault();
      showPhoto(index);
      gallery.showModal();
    }));
    gallery.querySelector('[data-gallery-close]').addEventListener('click', () => gallery.close());
    const previous = gallery.querySelector('[data-gallery-prev]');
    const next = gallery.querySelector('[data-gallery-next]');
    previous.disabled = next.disabled = photos.length < 2;
    previous.addEventListener('click', () => showPhoto(current - 1));
    next.addEventListener('click', () => showPhoto(current + 1));
    gallery.addEventListener('keydown', event => {
      if (event.key === 'ArrowLeft' || event.key === 'ArrowRight') {
        event.preventDefault();
        showPhoto(current + (event.key === 'ArrowLeft' ? -1 : 1));
      }
    });
  }
  const qrDialog = document.querySelector('.qr-dialog');
  if (qrDialog && typeof qrDialog.showModal === 'function') {
    document.querySelectorAll('[data-qr-open]').forEach(btn => {
      btn.addEventListener('click', () => qrDialog.showModal());
    });
    qrDialog.querySelector('[data-qr-close]')?.addEventListener('click', () => qrDialog.close());
    qrDialog.addEventListener('click', event => {
      if (event.target === qrDialog) qrDialog.close();
    });
  }
  document.querySelectorAll('form[data-confirm]').forEach(form => {
    form.addEventListener('submit', event => {
      if (!window.confirm(form.dataset.confirm)) event.preventDefault();
    });
  });
  const skeleton = document.querySelector('#page-loading');
  const main = document.querySelector('main');
  if (skeleton && main) {
    const header = document.querySelector('.app-header');
    let showTimer;
    let recoveryTimer;
    const clearLoading = () => {
      clearTimeout(showTimer);
      clearTimeout(recoveryTimer);
      skeleton.hidden = true;
      main.inert = false;
      main.removeAttribute('aria-busy');
    };
    const placeSkeleton = () => {
      const bounds = header?.getBoundingClientRect();
      skeleton.style.setProperty('--loading-top', (bounds?.bottom ?? 0) + 'px');
      skeleton.style.setProperty('--loading-left', (bounds?.left ?? 0) + 'px');
    };
    const beginLoading = () => {
      clearLoading();
      showTimer = setTimeout(() => {
        closeMobileMenu();
        placeSkeleton();
        main.setAttribute('aria-busy', 'true');
        main.inert = true;
        skeleton.hidden = false;
      }, 160);
    };
    window.addEventListener('pageshow', clearLoading);
    if (header) {
      const alignLoading = () => { if (!skeleton.hidden) placeSkeleton(); };
      if (window.ResizeObserver) new ResizeObserver(alignLoading).observe(header);
      else window.addEventListener('resize', alignLoading);
    }
    if (window.navigation) {
      window.navigation.addEventListener('navigate', event => {
        const url = new URL(event.destination.url);
        if (event.defaultPrevented || event.destination.sameDocument || event.downloadRequest != null || url.origin !== location.origin) return;
        beginLoading();
        event.signal.addEventListener('abort', clearLoading, { once: true });
      });
      window.navigation.addEventListener('navigateerror', clearLoading);
      window.navigation.addEventListener('navigatesuccess', clearLoading);
    } else {
      const pending = () => {
        beginLoading();
        // Older browsers do not report when a cross-document navigation is cancelled.
        recoveryTimer = setTimeout(clearLoading, 30000);
      };
      document.addEventListener('click', event => {
        const link = event.target.closest('a[href]');
        if (!link || event.defaultPrevented || event.button !== 0 || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
        if (link.hasAttribute('download') || (link.target && link.target !== '_self') || link.origin !== location.origin) return;
        if (link.hash && link.pathname === location.pathname && link.search === location.search) return;
        pending();
      });
      document.addEventListener('submit', event => {
        const form = event.target;
        if (!event.defaultPrevented && (!form.target || form.target === '_self') && new URL(form.action).origin === location.origin) pending();
      });
      document.addEventListener('keydown', event => { if (event.key === 'Escape') clearLoading(); });
    }
  }
  const addButton = document.querySelector('#add-card');
  const total = document.querySelector('#id_cards-TOTAL_FORMS');
  const cards = document.querySelector('#action-cards');
  addButton?.addEventListener('click', () => {
    const index = Number(total.value);
    if (index >= 20) return;
    const template = document.querySelector('#card-template').innerHTML.replaceAll('__prefix__', String(index));
    cards.insertAdjacentHTML('beforeend', template);
    total.value = index + 1;
    addButton.disabled = index + 1 >= 20;
    cards.lastElementChild.querySelector('input:not([type=hidden])')?.focus();
  });
  cards?.addEventListener('click', event => {
    if (!event.target.classList.contains('remove-card')) return;
    const card = event.target.closest('.action-form');
    if (card !== cards.lastElementChild) {
      window.alert('Hapus kartu tambahan dari urutan terakhir terlebih dahulu.');
      return;
    }
    if (!window.confirm('Hapus kartu tambahan ini sebelum dikirim?')) return;
    card.remove();
    total.value = Number(total.value) - 1;
    addButton.disabled = false;
  });
});
