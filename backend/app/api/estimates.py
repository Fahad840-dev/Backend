from datetime import datetime, timezone, timedelta
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from app.core.database import get_connection
from app.api.firebase_auth import get_current_user, resolve_local_user_id
from app.services.maps import get_route
from app.core.config import get_settings

router = APIRouter(prefix="/estimates", tags=["estimates"])

settings = get_settings()


# -------- Schemas --------

class ProviderProfileUpdate(BaseModel):
    base_latitude: float | None = None
    base_longitude: float | None = None
    service_radius_km: float | None = None


class ProviderPricingUpsert(BaseModel):
    category: str = Field(..., min_length=1)
    service_price_pkr: int = Field( ge=0)
    per_km_rate_pkr: int = Field( ge=0)
    minimum_travel_fee_pkr: int = Field( ge=0)


class EstimateCreate(BaseModel):
    job_type: str = Field(..., pattern="^(mechanic|partner)$")
    job_id: int | None = None
    category: str = Field(..., min_length=1)
    destination_lat: float
    destination_lng: float
    owner_vehicle: int | None = None


class ServicePriceRequest(BaseModel):
    service_price_pkr: int = Field( ge=0)


class RevisionRequest(BaseModel):
    additional_items: list[BaseModel] = []
    reason: str = Field(..., min_length=1)


class RevisionItem(BaseModel):
    label: str = Field(..., min_length=1)
    amount_pkr: int = Field( ge=0)


class DecisionRequest(BaseModel):
    decision: str = Field(..., pattern="^(approved|rejected)$")


class FinalChargesRequest(BaseModel):
    items: list[BaseModel] = []


# -------- Provider Profile --------

@router.get("/provider/profile")
def get_provider_profile(
    user=Depends(get_current_user)
):
    user_id = resolve_local_user_id(user)
    with get_connection() as conn:
        with conn.cursor() as cursor:
            cursor.execute(
                "SELECT base_latitude, base_longitude, service_radius_km, updated_at FROM provider_profiles WHERE user_id = %s",
                (user_id,)
            )
            row = cursor.fetchone()
            if not row:
                return {"base_latitude": None, "base_longitude": None, "service_radius_km": 50.0, "updated_at": None}
            return {
                "base_latitude": row["base_latitude"] if isinstance(row, dict) else row[0],
                "base_longitude": row["base_longitude"] if isinstance(row, dict) else row[1],
                "service_radius_km": row["service_radius_km"] if isinstance(row, dict) else row[2],
                "updated_at": row["updated_at"]
            }


@router.put("/provider/profile")
def put_provider_profile(
    payload: ProviderProfileUpdate,
    user=Depends(get_current_user)
):
    user_id = resolve_local_user_id(user)
    with get_connection() as conn:
        with conn.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO provider_profiles (user_id, base_latitude, base_longitude, service_radius_km, updated_at)
                VALUES (%s, %s, %s, %s, NOW())
                ON CONFLICT (user_id) DO UPDATE SET
                    base_latitude = EXCLUDED.base_latitude,
                    base_longitude = EXCLUDED.base_longitude,
                    service_radius_km = EXCLUDED.service_radius_km,
                    updated_at = NOW()
                RETURNING base_latitude, base_longitude, service_radius_km, updated_at
                """,
                (user_id, payload.base_latitude, payload.base_longitude, payload.service_radius_km)
            )
            row = cursor.fetchone()
            conn.commit()
            return {
                "base_latitude": row["base_latitude"] if isinstance(row, dict) else row[0],
                "base_longitude": row["base_longitude"] if isinstance(row, dict) else row[1],
                "service_radius_km": row["service_radius_km"] if isinstance(row, dict) else row[2],
                "updated_at": row["updated_at"]
            }


# -------- Provider Pricing --------

@router.get("/pricing/me")
def get_provider_pricing(
    user=Depends(get_current_user)
):
    user_id = resolve_local_user_id(user)
    with get_connection() as conn:
        with conn.cursor() as cursor:
            cursor.execute(
                "SELECT category, service_price_pkr, per_km_rate_pkr, minimum_travel_fee_pkr, version, updated_at FROM provider_pricing WHERE provider_user_id = %s",
                (user_id,)
            )
            rows = cursor.fetchall()
            result = []
            for r in rows:
                result.append({
                    "category": r["category"] if isinstance(r, dict) else r[0],
                    "service_price_pkr": r["service_price_pkr"] if isinstance(r, dict) else r[1],
                    "per_km_rate_pkr": r["per_km_rate_pkr"] if isinstance(r, dict) else r[2],
                    "minimum_travel_fee_pkr": r["minimum_travel_fee_pkr"] if isinstance(r, dict) else r[3],
                    "version": r["version"] if isinstance(r, dict) else r[4],
                    "updated_at": r["updated_at"]
                })
            return result if result else []


@router.put("/pricing/me")
def put_provider_pricing(
    payload: ProviderPricingUpsert,
    user=Depends(get_current_user)
):
    user_id = resolve_local_user_id(user)
    with get_connection() as conn:
        with conn.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO provider_pricing (provider_user_id, category, service_price_pkr, per_km_rate_pkr, minimum_travel_fee_pkr, version, created_at, updated_at)
                VALUES (%s, %s, %s, %s, %s, 1, NOW(), NOW())
                ON CONFLICT (provider_user_id, category) DO UPDATE SET
                    service_price_pkr = EXCLUDED.service_price_pkr,
                    per_km_rate_pkr = EXCLUDED.per_km_rate_pkr,
                    minimum_travel_fee_pkr = EXCLUDED.minimum_travel_fee_pkr,
                    version = provider_pricing.version + 1,
                    updated_at = NOW()
                RETURNING category, service_price_pkr, per_km_rate_pkr, minimum_travel_fee_pkr, version, updated_at
                """,
                (user_id, payload.category, payload.service_price_pkr, payload.per_km_rate_pkr, payload.minimum_travel_fee_pkr)
            )
            row = cursor.fetchone()
            conn.commit()
            return {
                "category": row["category"] if isinstance(row, dict) else row[0],
                "service_price_pkr": row["service_price_pkr"] if isinstance(row, dict) else row[1],
                "per_km_rate_pkr": row["per_km_rate_pkr"] if isinstance(row, dict) else row[2],
                "minimum_travel_fee_pkr": row["minimum_travel_fee_pkr"] if isinstance(row, dict) else row[3],
                "version": row["version"] if isinstance(row, dict) else row[4],
                "updated_at": row["updated_at"]
            }


# -------- Estimates --------

@router.post("")
def create_estimate(
    payload: EstimateCreate,
    user=Depends(get_current_user)
):
    user_id = resolve_local_user_id(user)
    # verify owner role
    with get_connection() as conn:
        with conn.cursor() as cursor:
            cursor.execute("SELECT role FROM profiles WHERE id = %s", (user_id,))
            row = cursor.fetchone()
            if not row:
                raise HTTPException(status_code=403, detail="User profile not found.")
            role = row["role"] if isinstance(row, dict) else row[0]
            if role != "ev_owner":
                raise HTTPException(status_code=403, detail="Only EV owner can create estimates.")

            # verify provider role matches job_type
            cursor.execute("SELECT id, role FROM profiles WHERE id = %s", (payload.provider_id,))
            prov_row = cursor.fetchone()
            if not prov_row:
                raise HTTPException(status_code=404, detail="Provider not found.")
            prov_role = prov_row["role"] if isinstance(prov_row, dict) else prov_row[1]
            if (payload.job_type == "mechanic" and prov_role != "mechanic") or \
               (payload.job_type == "partner" and prov_role != "partner"):
                raise HTTPException(status_code=403, detail="Provider role does not match job type.")

            # compute distance via maps
            route = get_route(payload.destination_lat, payload.destination_lng, 
                              prov_row["base_latitude"] or 0, prov_row["base_longitude"] or 0)
            distance_km = route["distance_km"]
            duration_sec = route["duration_seconds"]

            travel_charge = max(
                prov_row["minimum_travel_fee_pkr"] or 0,
                round(distance_km * (prov_row["per_km_rate_pkr"] or 0))
            )
            service_charge = (prov_row["service_price_pkr"] or 0)
            total = travel_charge + service_charge

            cursor.execute(
                """
                INSERT INTO estimates (job_type, job_id, owner_id, provider_id, category, destination_lat, destination_lng, distance_km, travel_charge_pkr, service_charge_pkr, total_pkr, status, created_at, updated_at)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'pending', NOW(), NOW())
                RETURNING id, status
                """,
                (payload.job_type, payload.job_id, user_id, payload.provider_id, payload.category,
                 payload.destination_lat, payload.destination_lng, distance_km, travel_charge, service_charge, total)
            )
            row = cursor.fetchone()
            conn.commit()
            eid = row["id"] if isinstance(row, dict) else row[0]
            return {"estimate_id": eid, "status": row["status"] if isinstance(row, dict) else row[1],
                    "distance_km": distance_km, "travel_charge_pkr": travel_charge,
                    "service_charge_pkr": service_charge, "total_pkr": total, "status": "pending"}


@router.get("/{estimate_id}")
def get_estimate(
    estimate_id: int,
    user=Depends(get_current_user)
):
    user_id = resolve_local_user_id(user)
    with get_connection() as conn:
        with conn.cursor() as cursor:
            cursor.execute(
                "SELECT id, job_type, job_id, owner_id, provider_id, category, version, parent_estimate_id, status, distance_km, travel_charge_pkr, service_charge_pkr, total_pkr, approved_amount_pkr, approved_at, revision_reason, created_at, updated_at FROM estimates WHERE id = %s",
                (estimate_id,)
            )
            row = cursor.fetchone()
            if not row:
                raise HTTPException(status_code=404, detail="Estimate not found.")
            return {
                "id": row["id"] if isinstance(row, dict) else row[0],
                "job_type": row["job_type"] if isinstance(row, dict) else row[1],
                "job_id": row["job_id"] if isinstance(row, dict) else row[2],
                "owner_id": row["owner_id"] if isinstance(row, dict) else row[3],
                "provider_id": row["provider_id"] if isinstance(row, dict) else row[4],
                "category": row["category"] if isinstance(row, dict) else row[5],
                "version": row["version"] if isinstance(row, dict) else row[6],
                "parent_estimate_id": row["parent_estimate_id"] if isinstance(row, dict) else row[7],
                "status": row["status"] if isinstance(row, dict) else row[8],
                "distance_km": row["distance_km"] if isinstance(row, dict) else row[9],
                "travel_charge_pkr": row["travel_charge_pkr"] if isinstance(row, dict) else row[10],
                "service_charge_pkr": row["service_charge_pkr"] if isinstance(row, dict) else row[11],
                "total_pkr": row["total_pkr"] if isinstance(row, dict) else row[12],
                "approved_amount_pkr": row["approved_amount_pkr"] if isinstance(row, dict) else row[13],
                "approved_at": row["approved_at"],
                "revision_reason": row["revision_reason"],
                "created_at": row["created_at"],
                "updated_at": row["updated_at"]
            }


@router.get("")
def list_estimates(
    job_type: str | None = None,
    job_id: int | None = None,
    user=Depends(get_current_user)
):
    user_id = resolve_local_user_id(user)
    with get_connection() as conn:
        with conn.cursor() as cursor:
            sql = "SELECT id, job_type, job_id, owner_id, provider_id, category, version, status, distance_km, travel_charge_pkr, service_charge_pkr, total_pkr, approved_amount_pkr, approved_at, created_at FROM estimates WHERE 1=1"
            params = []
            if job_type:
                sql += " AND job_type = %s"
                params.append(job_type)
            if job_id is not None:
                sql += " AND job_id = %s"
                params.append(job_id)
            if user_id:
                sql += " AND owner_id = %s"
                params.append(user_id)
            sql += " ORDER BY created_at DESC"
            cursor.execute(sql, params)
            rows = cursor.fetchall()
            result = []
            for r in rows:
                result.append({
                    "id": r["id"] if isinstance(r, dict) else r[0],
                    "job_type": r["job_type"] if isinstance(r, dict) else r[1],
                    "job_id": r["job_id"] if isinstance(r, dict) else r[2],
                    "owner_id": r["owner_id"] if isinstance(r, dict) else r[3],
                    "provider_id": r["provider_id"] if isinstance(r, dict) else r[4],
                    "category": r["category"] if isinstance(r, dict) else r[5],
                    "version": r["version"] if isinstance(r, dict) else r[6],
                    "status": r["status"] if isinstance(r, dict) else r[7],
                    "distance_km": r["distance_km"] if isinstance(r, dict) else r[8],
                    "travel_charge_pkr": r["travel_charge_pkr"] if isinstance(r, dict) else r[9],
                    "service_charge_pkr": r["service_charge_pkr"] if isinstance(r, dict) else r[10],
                    "total_pkr": r["total_pkr"] if isinstance(r, dict) else r[11],
                    "approved_amount_pkr": r["approved_amount_pkr"] if isinstance(r, dict) else r[12],
                    "approved_at": r["approved_at"],
                    "created_at": r["created_at"]
                })
            return result


# -------- Service Price --------

@router.post("/{estimate_id}/service-price")
def add_service_price(
    estimate_id: int,
    payload: ServicePriceRequest,
    user=Depends(get_current_user)
):
    user_id = resolve_local_user_id(user)
    with get_connection() as conn:
        with conn.cursor() as cursor:
            cursor.execute(
                "SELECT owner_id, status, provider_id FROM estimates WHERE id = %s",
                (estimate_id,)
            )
            row = cursor.fetchone()
            if not row:
                raise HTTPException(status_code=404, detail="Estimate not found.")
            owner_id = row["owner_id"] if isinstance(row, dict) else row[0]
            status = row["status"] if isinstance(row, dict) else row[1]
            prov_id = row["provider_id"] if isinstance(row, dict) else row[2]

            if user_id != owner_id:
                raise HTTPException(status_code=403, detail="Only the owner can add service price.")

            if status not in ("pending", "awaiting_service_price"):
                raise HTTPException(status_code=400, detail=f"Cannot add price to estimate with status '{status}'.")

            cursor.execute(
                "UPDATE estimates SET service_charge_pkr = %s, status = 'pending', updated_at = NOW() WHERE id = %s",
                (payload.service_price_pkr, estimate_id)
            )
            conn.commit()
    return {"status": "success", "service_charge_pkr": payload.service_price_pkr, "status": "pending"}


# -------- Approve/Reject --------

@router.post("/{estimate_id}/approve")
def approve_estimate(
    estimate_id: int,
    user=Depends(get_current_user)
):
    user_id = resolve_local_user_id(user)
    with get_connection() as conn:
        with conn.cursor() as cursor:
            cursor.execute(
                "SELECT owner_id, status FROM estimates WHERE id = %s",
                (estimate_id,)
            )
            row = cursor.fetchone()
            if not row:
                raise HTTPException(status_code=404, detail="Estimate not found.")
            owner_id = row["owner_id"] if isinstance(row, dict) else row[0]
            status = row["status"] if isinstance(row, dict) else row[1]

            if user_id != owner_id:
                raise HTTPException(status_code=403, detail="Only the owner can approve.")

            if status not in ("pending", "awaiting_service_price"):
                raise HTTPException(status_code=400, detail=f"Cannot approve estimate with status '{status}'.")

            cursor.execute(
                "UPDATE estimates SET status = 'approved', approved_amount_pkr = total_pkr, approved_at = NOW(), updated_at = NOW() WHERE id = %s",
                (estimate_id,)
            )
            conn.commit()
    return {"status": "approved", "approved_amount_pkr": row["total_pkr"] if isinstance(row, dict) else row[2]}


@router.post("/{estimate_id}/reject")
def reject_estimate(
    estimate_id: int,
    user=Depends(get_current_user)
):
    user_id = resolve_local_user_id(user)
    with get_connection() as conn:
        with conn.cursor() as cursor:
            cursor.execute(
                "SELECT owner_id, status FROM estimates WHERE id = %s",
                (estimate_id,)
            )
            row = cursor.fetchone()
            if not row:
                raise HTTPException(status_code=404, detail="Estimate not found.")
            owner_id = row["owner_id"] if isinstance(row, dict) else row[0]
            status = row["status"] if isinstance(row, dict) else row[1]

            if user_id != owner_id:
                raise HTTPException(status_code=403, detail="Only the owner can reject.")

            cursor.execute(
                "UPDATE estimates SET status = 'rejected', revised_at = NOW(), updated_at = NOW() WHERE id = %s",
                (estimate_id,)
            )
            conn.commit()
    return {"status": "rejected"}


# -------- Revisions --------

@router.post("/{estimate_id}/revisions")
def create_revision(
    estimate_id: int,
    payload: RevisionRequest,
    user=Depends(get_current_user)
):
    user_id = resolve_local_user_id(user)
    with get_connection() as conn:
        with conn.cursor() as cursor:
            cursor.execute(
                "SELECT id, status, provider_id, total_pkr FROM estimates WHERE id = %s",
                (estimate_id,)
            )
            row = cursor.fetchone()
            if not row:
                raise HTTPException(status_code=404, detail="Estimate not found.")
            status = row["status"] if isinstance(row, dict) else row[2]
            prov_id = row["provider_id"] if isinstance(row, dict) else row[3]

            if status != "approved":
                raise HTTPException(status_code=400, detail=f"Can only revise approved estimates. Current status: '{status}'.")

            # check user is the provider
            cursor.execute("SELECT role FROM profiles WHERE id = %s", (user_id,))
            prov_row = cursor.fetchone()
            prov_role = prov_row["role"] if isinstance(prov_row, dict) else prov_row[0]
            if (payload.job_type == "mechanic" and prov_role != "mechanic") or \
               (payload.job_type == "partner" and prov_role != "partner"):
                raise HTTPException(status_code=403, detail="Only the assigned provider can create revisions.")

            # build new estimate as a new version
            parent_id = row["id"]
            new_version = (row["version"] if isinstance(row, dict) and row.get("version") else 1) + 1

            # compute travel from parent or from provider base
            # For simplicity, reuse the parent's distance
            parent_dist = None
            if parent_id:
                cursor.execute(
                    "SELECT distance_km FROM estimates WHERE id = %s", (parent_id,)
                )
                pd = cursor.fetchone()
                parent_dist = pd["distance_km"] if isinstance(pd, dict) else pd[0]

            travel = parent_dist
            service = None
            # sum parent service charges from items, or use 0
            # We'll set total based on existing + additional

            # Insert new estimate row
            cursor.execute(
                """
                INSERT INTO estimates (job_type, job_id, owner_id, provider_id, category, version, parent_estimate_id, status, distance_km, travel_charge_pkr, service_charge_pkr, total_pkr, approved_amount_pkr, approved_at, revision_reason, created_at, updated_at)
                VALUES (%s, %s, %s, %s, %s, %s, %s, 'pending', %s, %s, %s, %s, NULL, NULL, %s, NOW(), NOW())
                RETURNING id
                """,
                (prov_row.get("job_type") if isinstance(prov_row, dict) else prov_row[0] if len(prov_row) > 0 else "mechanic",
                 None, user_id, prov_id, None, new_version, parent_id,
                 parent_dist or 0, 0, 0, 0, datetime.utcnow())
            )
            new_eid = cursor.fetchone()[0] if isinstance(cursor.fetchone(), dict) else cursor.fetchone()[0]

            # Insert additional items
            for item in payload.additional_items:
                cursor.execute(
                    """
                    INSERT INTO estimate_items (estimate_id, item_type, label, estimated_amount_pkr, final_amount_pkr, difference_reason)
                    VALUES (%s, %s, %s, %s, %s, %s)
                    """,
                    (new_eid, item.get("type", "additional"), item["label"], item["amount_pkr"], None, None)
                )

            # Recalc total = travel + service (from parent) + additional
            # We'll set total_pkr = travel + sum of additional
            add_total = sum(item["amount_pkr"] for item in payload.additional_items)
            total = (parent_dist or 0) + add_total if parent_dist else add_total

            cursor.execute(
                "UPDATE estimates SET total_pkr = %s, updated_at = NOW() WHERE id = %s",
                (total, new_eid)
            )
            conn.commit()
    return {"revision_id": new_eid, "status": "pending", "total_pkr": total,
            "additional_items": payload.additional_items}


@router.post("/revisions/{revision_id}/decision")
def revision_decision(
    revision_id: int,
    payload: DecisionRequest,
    user=Depends(get_current_user)
):
    user_id = resolve_local_user_id(user)
    with get_connection() as conn:
        with conn.cursor() as cursor:
            cursor.execute(
                "SELECT owner_id, status FROM estimates WHERE id = %s",
                (revision_id,)
            )
            row = cursor.fetchone()
            if not row:
                raise HTTPException(status_code=404, detail="Revision not found.")
            owner_id = row["owner_id"] if isinstance(row, dict) else row[0]
            status = row["status"] if isinstance(row, dict) else row[1]

            if user_id != owner_id:
                raise HTTPException(status_code=403, detail="Only the owner can decide on revisions.")

            if payload.decision == "approved":
                cursor.execute(
                    "UPDATE estimates SET status = 'approved', approved_amount_pkr = total_pkr, approved_at = NOW(), updated_at = NOW() WHERE id = %s",
                    (revision_id,)
                )
            else:
                cursor.execute(
                    "UPDATE estimates SET status = 'rejected', updated_at = NOW() WHERE id = %s",
                    (revision_id,)
                )
            conn.commit()
    return {"status": payload.decision}


# -------- Final Charges --------

@router.patch("/{estimate_id}/final-charges")
def set_final_charges(
    estimate_id: int,
    payload: FinalChargesRequest,
    user=Depends(get_current_user)
):
    user_id = resolve_local_user_id(user)
    with get_connection() as conn:
        with conn.cursor() as cursor:
            cursor.execute(
                "SELECT owner_id, status FROM estimates WHERE id = %s",
                (estimate_id,)
            )
            row = cursor.fetchone()
            if not row:
                raise HTTPException(status_code=404, detail="Estimate not found.")
            owner_id = row["owner_id"] if isinstance(row, dict) else row[0]
            status = row["status"] if isinstance(row, dict) else row[1]

            if user_id != owner_id:
                raise HTTPException(status_code=403, detail="Only the owner can set final charges.")

            if status not in ("approved", "rejected"):
                raise HTTPException(status_code=400, detail=f"Cannot set final charges for status '{status}'.")

            # insert/update final amounts for items
            for item in payload.items:
                cursor.execute(
                    """
                    UPDATE estimate_items SET final_amount_pkr = %s, difference_reason = %s WHERE estimate_id = %s AND id = %s
                    """,
                    (item.get("final_amount_pkr"), item.get("difference_reason"), estimate_id, item.get("item_id"))
                )

            # recalc total from final items + travel/service
            cursor.execute(
                "SELECT travel_charge_pkr, service_charge_pkr FROM estimates WHERE id = %s",
                (estimate_id,)
            )
            fields = cursor.fetchone()
            travel = fields["travel_charge_pkr"] if isinstance(fields, dict) else fields[0]
            service = fields["service_charge_pkr"] if isinstance(fields, dict) else fields[1]

            # sum final items
            cursor.execute(
                "SELECT id, final_amount_pkr FROM estimate_items WHERE estimate_id = %s AND final_amount_pkr IS NOT NULL",
                (estimate_id,)
            )
            items_rows = cursor.fetchall()
            final_sum = sum(r["final_amount_pkr"] if isinstance(r, dict) else r[1] for r in items_rows) if items_rows else 0

            total = travel + service + final_sum
            cursor.execute(
                "UPDATE estimates SET total_pkr = %s, updated_at = NOW() WHERE id = %s",
                (total, estimate_id)
            )
            conn.commit()
    return {"status": "success", "total_pkr": total}


# -------- Invoice --------

@router.get("/jobs/{job_type}/{job_id}/invoice")
def get_invoice(
    job_type: str,
    job_id: int,
    user=Depends(get_current_user)
):
    user_id = resolve_local_user_id(user)
    with get_connection() as conn:
        with conn.cursor() as cursor:
            # get latest approved estimate for this job
            cursor.execute(
                """
                SELECT e.id, e.job_type, e.owner_id, e.provider_id, e.category, e.version,
                       e.status, e.distance_km, e.travel_charge_pkr, e.service_charge_pkr, e.total_pkr,
                       e.approved_amount_pkr, e.approved_at,
                       COALESCE(json_agg(json_build_object('id', item.id, 'item_type', item.item_type, 'label', item.label, 'estimated_amount_pkr', item.estimated_amount_pkr, 'final_amount_pkr', item.final_amount_pkr, 'difference_reason', item.difference_reason) ORDER BY item.id), '[]'::json) AS items
                FROM estimates e
                LEFT JOIN estimate_items item ON item.estimate_id = e.id
                WHERE e.job_type = %s AND e.job_id = %s AND e.status = 'approved'
                GROUP BY e.id
                ORDER BY e.version DESC, e.id DESC
                LIMIT 1
                """,
                (job_type, job_id)
            )
            row = cursor.fetchone()
            if not row:
                return {"estimate_id": None, "items": [], "estimated_total": 0, "final_total": 0}

            # sums
            total_est = row["total_pkr"] if isinstance(row, dict) else row[10]  # index 10 is total_pkr
            total_final = row["total_pkr"] if isinstance(row, dict) else row[10]

            # build item list
            items = row[11] if isinstance(row, dict) else row[12]  # json_agg result

            return {
                "estimate_id": row["id"] if isinstance(row, dict) else row[0],
                "job_type": row["job_type"] if isinstance(row, dict) else row[1],
                "job_id": job_id,
                "category": row["category"] if isinstance(row, dict) else row[5],
                "version": row["version"] if isinstance(row, dict) else row[6],
                "status": row["status"] if isinstance(row, dict) else row[7],
                "distance_km": row["distance_km"] if isinstance(row, dict) else row[8],
                "travel_charge_pkr": row["travel_charge_pkr"] if isinstance(row, dict) else row[9],
                "service_charge_pkr": row["service_charge_pkr"] if isinstance(row, dict) else row[10],
                "estimated_total": total_est,
                "final_total": total_final,
                "items": items
            }
