# Oracle Cloud Always Free: not recommended

Kept for the record. Cloud Run is the chosen host; see `../cloudrun/`.

Oracle's documentation states that idle Always Free compute instances may be
reclaimed, where idle means CPU, network and memory all under 20% across a
7-day period. This app is visited occasionally and sits at zero otherwise, so
an instance running it qualifies for reclamation almost continuously.

The free Ampere allowance is 2 OCPU and 12 GB of memory, and capacity errors
when creating A1 instances are common.

Source: https://docs.oracle.com/en-us/iaas/Content/FreeTier/freetier_topic-Always_Free_Resources.htm
