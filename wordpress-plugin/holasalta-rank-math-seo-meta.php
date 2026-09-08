<?php
/**
 * Plugin Name: HolaSalta Rank Math SEO Meta (REST)
 * Description: Registers the Rank Math SEO meta fields used by the
 *              Scrapping_HolaSalta publishing pipeline as REST-editable
 *              post meta, so the pipeline can set them via the WordPress
 *              REST API when creating a post.
 * Version:     1.0.0
 *
 * IMPORTANT — this repository does not own WordPress-side plugin code: the
 * "HolaSalta Migration Support" plugin that registers `_source_id`, the
 * `pipeline_source_id` REST filter, the duplicate-post guard, and the
 * `_holasalta_social_og_image_*` / `rank_math_facebook_image` /
 * `rank_math_twitter_image` meta lives only on the live WordPress site (see
 * docs/WORDPRESS_PUBLISHING.md and docs/R2_OG_IMAGES.md).
 *
 * This file is a standalone, drop-in companion: install it as
 * wp-content/mu-plugins/holasalta-rank-math-seo-meta.php (mu-plugins load
 * automatically, no activation needed), or merge the
 * holasalta_register_rank_math_seo_meta() body into the existing
 * "HolaSalta Migration Support" plugin next to its current OG/R2 meta
 * registrations. It does NOT touch any existing meta registration —
 * `_holasalta_social_og_image_*`, `rank_math_facebook_image`, and
 * `rank_math_twitter_image` are left exactly as they are.
 */

if (!defined('ABSPATH')) {
    exit; // Direct access not allowed.
}

add_action('init', 'holasalta_register_rank_math_seo_meta');

/**
 * Registers the 7 Rank Math SEO meta keys used by pipeline/wordpress/seo_meta.py.
 * All of them are single, plain-text, show_in_rest=true post meta.
 */
function holasalta_register_rank_math_seo_meta() {
    $seo_meta_keys = array(
        'rank_math_title',
        'rank_math_description',
        'rank_math_focus_keyword',
        'rank_math_facebook_title',
        'rank_math_facebook_description',
        'rank_math_twitter_title',
        'rank_math_twitter_description',
    );

    foreach ($seo_meta_keys as $meta_key) {
        register_post_meta('post', $meta_key, array(
            'type'              => 'string',
            'single'            => true,
            'show_in_rest'      => true,
            'sanitize_callback' => 'holasalta_sanitize_seo_meta_text',
            'auth_callback'     => 'holasalta_seo_meta_auth_callback',
        ));
    }
}

/**
 * Plain-text sanitizer: strips all HTML tags and trims whitespace. None of
 * these fields (titles, descriptions, focus keyword) should ever contain
 * markup — Rank Math renders them as plain text in <title>/<meta> tags.
 */
function holasalta_sanitize_seo_meta_text($value) {
    $no_tags = wp_strip_all_tags((string) $value, true);
    return sanitize_text_field($no_tags);
}

/**
 * Same auth gate used for `_holasalta_social_og_image_*` / `_source_id`:
 * only users who can edit the post (or create posts, when there is no post
 * id yet during a REST creation request) may set these meta via REST.
 */
function holasalta_seo_meta_auth_callback($allowed, $meta_key, $post_id) {
    if ($post_id) {
        return current_user_can('edit_post', $post_id);
    }
    return current_user_can('edit_posts');
}
