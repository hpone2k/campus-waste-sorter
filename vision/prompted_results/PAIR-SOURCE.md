# Separate pear and can photographs

Six real tabletop views from the Household Objects in Tabletop Scenarios (HOTS) dataset show a physical pear and an aluminum beverage can in the same RGB exposure. The authors list the pear material as organic and the five soda can instances as aluminum. The six views reuse one pear specimen and several cans across three scene sequences. They measure how placement and angle affect a two-object decision. [Author repository and catalogue](https://github.com/gtziafas/HOTS/tree/c8ddb27143876b805b9b611dde753659de2280be)

The source archive contained 18 frames with annotations for both objects. Before inference, a reviewer checked six crops where the pear and selected can were visible, their annotated boxes had little or no overlap, and no third annotated object's box intersected the crop. Each crop was cut directly from the original 640×480 sensor frame, using the smallest enclosing rectangle around the two publisher boxes plus seven pixels of padding on each side. Pixels, object positions and orientation are preserved. The source scene, crop rectangle, original and derived SHA-256, and transformed ground-truth coordinates are recorded. No source image files are redistributed. [Frozen manifest](pear-can-manifest.json) · [Image reconstruction](build_pairs.py)

Both objects count as correctly routed and located when the API returns `multiple` and two separate class-correct boxes each overlap the corresponding publisher annotation by at least 0.50 intersection over union. Can and General waste receive independent scores. The stricter exactly-two score also requires zero extra boxes. An explicit fallback to General waste at the pear location can satisfy the routing criterion. The CSV records its fallback reason or matched prompt so semantic recognition can be assessed separately. [Scorer](score_pairs.py)

Run from the project root. The selected evaluation release used port 8777 and the final output folder. Port 8776 was the earlier prompted release.

```powershell
python vision/prompted_results/build_pairs.py
python vision/prompted_results/score_pairs.py --endpoint http://127.0.0.1:8777/api/detect --output-dir vision/prompted_results/final
```

