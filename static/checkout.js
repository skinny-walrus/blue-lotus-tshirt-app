const cartKey = 'blueLotusCart';
const checkout = document.querySelector('[data-csrf]');
const form = document.getElementById('shippingForm');
const error = document.getElementById('checkoutError');
const pay = document.getElementById('payOrder');
const cancel = document.getElementById('cancelOrder');
const receipt = document.querySelector('[data-paid-order]');

async function postCheckout(url, body) {
  const response = await fetch(url, {
    method: 'POST',
    headers: {'Content-Type': 'application/json', 'X-CSRF-Token': checkout.dataset.csrf},
    body: JSON.stringify(body),
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.error || 'Checkout could not continue. Please try again.');
  return data;
}

async function showCheckoutResult(button, task) {
  button.disabled = true;
  error.textContent = '';
  try {
    await task();
  } catch (failure) {
    error.textContent = failure.message;
    error.focus();
    button.disabled = false;
  }
}

if (form) {
  let storedCart = '';
  let cart = [];
  try {
    storedCart = localStorage.getItem(cartKey);
    const parsed = JSON.parse(storedCart || '[]');
    if (Array.isArray(parsed)) cart = parsed.filter(item => item && typeof item.breed === 'string');
  } catch {
    // Treat an unreadable cart as empty.
  }
  const list = document.getElementById('checkoutCart');
  for (const {breed, color, size, logo_style: style, quantity} of cart) {
    const row = document.createElement('li');
    row.textContent = [breed, color, size, style, `Qty ${quantity}`].filter(Boolean).join(' · ');
    list.append(row);
  }
  const button = form.querySelector('button');
  if (!cart.length) {
    const item = document.createElement('li');
    item.textContent = 'Your cart is empty.';
    list.append(item);
    button.disabled = true;
  }

  form.addEventListener('submit', event => {
    event.preventDefault();
    if (!cart.length || button.disabled) return;
    showCheckoutResult(button, async () => {
      const customer = Object.fromEntries(new FormData(form));
      const consent = customer.consent === 'on';
      delete customer.consent;
      const items = cart.map(({breed, color, size, quantity, logo_style}) => ({breed, color, size, quantity, logo_style}));
      const {review_url: reviewUrl} = await postCheckout(form.dataset.url, {customer, consent, items});
      try {
        sessionStorage.setItem(`checkout-cart:${reviewUrl.split('/').pop()}`, storedCart);
      } catch {
        // Customers can still check out when session storage is unavailable.
      }
      location.assign(reviewUrl);
    });
  });
}

if (pay) {
  pay.addEventListener('click', () => showCheckoutResult(pay, async () => {
    const result = await postCheckout(pay.dataset.url, {total_cents: Number(pay.dataset.total)});
    location.assign(result.checkout_url);
  }));
}

if (cancel) {
  cancel.addEventListener('click', () => showCheckoutResult(cancel, async () => {
    const result = await postCheckout(cancel.dataset.url, {});
    location.assign(result.checkout_url);
  }));
}

if (receipt) {
  const key = `checkout-cart:${receipt.dataset.paidOrder}`;
  try {
    if (sessionStorage.getItem(key) === localStorage.getItem(cartKey)) localStorage.removeItem(cartKey);
    sessionStorage.removeItem(key);
  } catch {
    // The receipt remains available when browser storage is disabled.
  }
}
