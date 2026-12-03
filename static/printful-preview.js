/* Template coordinates share one containing block in the normal and zoom views. */
function applyPrintfulPreview(shirt, view, side, photo) {
  const garment = shirt.querySelector('.garment');
  const artwork = shirt.querySelector(`[data-printful-art="${side}"]`);
  shirt.classList.toggle('printful-template', Boolean(view || photo));
  shirt.classList.toggle('has-mockup', Boolean(photo));
  if (photo) {
    shirt.style.aspectRatio = photo.aspect_ratio;
    garment.src = photo.image_path;
    garment.style.removeProperty('background-color');
    garment.style.filter = 'none';
    return true;
  }
  if (!view) {
    shirt.style.removeProperty('aspect-ratio');
    garment.style.removeProperty('background-color');
    return false;
  }
  shirt.style.aspectRatio = view.aspect_ratio;
  garment.src = view.image_path;
  garment.style.backgroundColor = view.background_color || '';
  garment.style.filter = 'none';
  artwork.src = view.artwork_path;
  for (const [property, value] of Object.entries(view.box)) {
    artwork.style[property] = `${value}%`;
  }
  return true;
}
