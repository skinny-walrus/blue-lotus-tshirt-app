import {mountCollectionCart} from './collection-cart.js?v=mindful-goods1';

const cart = mountCollectionCart();
for (const form of document.querySelectorAll('[data-goods-name]')) {
  form.addEventListener('submit', event => {
    event.preventDefault();
    const breed = form.dataset.goodsName;
    const {color, size} = cart.goodsFor(breed);
    cart.add({breed, color, size, quantity: form.elements.quantity.valueAsNumber});
  });
}
