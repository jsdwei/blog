find . -type f \( -iname "*.jpg" -o -iname "*.jpeg" -o -iname "*.png" -o -iname "*.heic" \) | while read img; do

  fname=$(basename "$img")

  # 跳过已按日期命名
  if [[ "$fname" =~ ^[0-9]{4}-[0-9]{2}-[0-9]{2}_[0-9]{2}-[0-9]{2}-[0-9]{2} ]]; then
    echo "已跳过（已命名）：$img"
    continue
  fi

  dt=$(exiftool -d "%Y-%m-%d_%H-%M-%S" -DateTimeOriginal "$img" 2>/dev/null | awk -F': ' '{print $2}')

  if [ -z "$dt" ]; then
    echo "已跳过（无EXIF）：$img"
    continue
  fi

  dir=$(dirname "$img")
  ext="${img##*.}"
  new="${dt}.${ext}"

  i=1
  while [ -f "$dir/$new" ]; do
    new="${dt}_${i}.${ext}"
    ((i++))
  done

  mv -n "$img" "$dir/$new"
  echo "重命名：$img → $dir/$new"
done