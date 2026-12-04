const key = 'blueLotusCart';
const money = cents => new Intl.NumberFormat('en-US', {
  style: 'currency', currency: 'USD',
}).format(cents / 100);

export function mountCollectionCart() {
  const config = JSON.parse(document.getElementById('collectionCartConfig').textContent);
  const dialog = document.getElementById('cartDialog');
  const count = document.getElementById('cartCount');
  const items = document.getElementById('cartItems');
  const subtotal = document.getElementById('subtotal');
  const checkout = document.getElementById('checkoutButton');
  const message = document.getElementById('cartMessage');

  function goodsFor(name) {
    return Object.hasOwn(config.goods, name) ? config.goods[name] : null;
  }

  function unitPrice(item) {
    return goodsFor(item.breed)?.price_cents ??
      (config.base_cents + (item.size === '2XL' ? config['2xl_surcharge_cents'] : 0) +
       (item.logo_style === 'embroidered' ? config.embroidery_surcharge_cents : 0));
  }

  function load() {
    try {
      const saved = JSON.parse(localStorage.getItem(key) || '[]');
      if (!Array.isArray(saved)) return [];
      return saved.filter(item => {
        if (!item || typeof item.breed !== 'string' || !Number.isInteger(item.quantity) ||
            item.quantity < 1 || item.quantity > 10) return false;
        const goods = goodsFor(item.breed);
        if (goods) return item.color === goods.color && item.size === goods.size;
        return config.colors.includes(item.color) && config.sizes.includes(item.size);
      });
    } catch {
      return [];
    }
  }

  function save(cart) {
    try {
      localStorage.setItem(key, JSON.stringify(cart));
      return true;
    } catch {
      message.textContent = 'Your browser could not save the cart. Please allow local storage and try again.';
      return false;
    }
  }

  function render(cart) {
    count.textContent = cart.reduce((total, item) => total + item.quantity, 0);
    items.replaceChildren();
    if (!cart.length) items.textContent = 'Your cart is empty.';
    for (const [index, item] of cart.entries()) {
      const row = document.createElement('article');
      row.className = 'cart-item';
      const detail = document.createElement('div');
      const name = document.createElement('strong');
      name.textContent = item.breed + (goodsFor(item.breed) ? '' : ' Tee');
      const info = document.createElement('p');
      const details = [item.color, item.size];
      if (item.logo_style) details.push(item.logo_style === 'embroidered' ? 'Embroidered' : 'Printed');
      info.textContent = [...details, 'Qty ' + item.quantity, money(unitPrice(item) * item.quantity)].join(' · ');
      detail.append(name, info);
      const remove = document.createElement('button');
      remove.type = 'button';
      remove.textContent = 'Remove';
      remove.setAttribute('aria-label', 'Remove ' + item.breed + ' ' + item.color + ' ' + item.size);
      remove.onclick = () => {
        const remaining = cart.filter((_, position) => position !== index);
        if (save(remaining)) render(remaining);
      };
      row.append(detail, remove);
      items.append(row);
    }
    subtotal.textContent = money(cart.reduce((total, item) => total + unitPrice(item) * item.quantity, 0));
    checkout.disabled = !cart.length;
  }

  function add(item) {
    const cart = load();
    const same = cart.find(row => row.breed === item.breed && row.color === item.color && row.size === item.size &&
      (row.logo_style ?? 'printed') === (item.logo_style ?? 'printed'));
    if (same && same.quantity + item.quantity > 10) {
      message.textContent = 'You can add up to 10 of the same item. Adjust the quantity in your cart first.';
      return;
    }
    if (!same && cart.length >= 20) {
      message.textContent = 'Your cart can contain up to 20 selections.';
      return;
    }
    if (same) {
      same.quantity += item.quantity;
      same.unit_price_cents = unitPrice(item);
    } else {
      cart.push({...item, unit_price_cents: unitPrice(item)});
    }
    if (save(cart)) {
      message.textContent = 'Added to your cart.';
      render(cart);
      dialog.showModal();
    }
  }

  document.getElementById('cartOpen').onclick = () => {
    render(load());
    dialog.showModal();
  };
  document.getElementById('cartClose').onclick = () => dialog.close();
  checkout.onclick = () => {
    const cart = load();
    if (cart.length && save(cart)) location.href = '/checkout';
  };
  window.addEventListener('pageshow', () => render(load()));
  render(load());
  return {add, goodsFor};
}
