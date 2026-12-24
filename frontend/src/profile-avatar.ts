export const AVATAR_UPLOAD_SIZE = 512;

const AVATAR_UPLOAD_QUALITY = 0.82;

export function fileToDataUrl(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result || ""));
    reader.onerror = () => reject(reader.error || new Error("图片读取失败"));
    reader.readAsDataURL(file);
  });
}

function loadImageFromDataUrl(dataUrl: string): Promise<HTMLImageElement> {
  return new Promise((resolve, reject) => {
    const image = new Image();
    image.onload = () => resolve(image);
    image.onerror = () => reject(new Error("头像处理失败"));
    image.src = dataUrl;
  });
}

export async function processAvatarFile(
  file: File,
): Promise<{ file: File; dataUrl: string }> {
  if (!file.type.startsWith("image/")) throw new Error("请选择图片文件");
  const originalDataUrl = await fileToDataUrl(file);
  const image = await loadImageFromDataUrl(originalDataUrl);
  const sourceWidth = image.naturalWidth || image.width;
  const sourceHeight = image.naturalHeight || image.height;
  if (!sourceWidth || !sourceHeight) throw new Error("头像处理失败");

  const sourceSize = Math.min(sourceWidth, sourceHeight);
  const sourceX = Math.floor((sourceWidth - sourceSize) / 2);
  const sourceY = Math.floor((sourceHeight - sourceSize) / 2);
  const canvas = document.createElement("canvas");
  canvas.width = AVATAR_UPLOAD_SIZE;
  canvas.height = AVATAR_UPLOAD_SIZE;
  const context = canvas.getContext("2d");
  if (!context) throw new Error("当前环境不支持图片处理");
  context.fillStyle = "#ffffff";
  context.fillRect(0, 0, AVATAR_UPLOAD_SIZE, AVATAR_UPLOAD_SIZE);
  context.imageSmoothingEnabled = true;
  context.imageSmoothingQuality = "high";
  context.drawImage(
    image,
    sourceX,
    sourceY,
    sourceSize,
    sourceSize,
    0,
    0,
    AVATAR_UPLOAD_SIZE,
    AVATAR_UPLOAD_SIZE,
  );

  const blob = await new Promise<Blob>((resolve, reject) => {
    canvas.toBlob(
      (result) => result ? resolve(result) : reject(new Error("头像处理失败")),
      "image/jpeg",
      AVATAR_UPLOAD_QUALITY,
    );
  });
  const processedFile = new File([blob], "profile-avatar.jpg", {
    type: "image/jpeg",
    lastModified: Date.now(),
  });
  return { file: processedFile, dataUrl: await fileToDataUrl(processedFile) };
}
