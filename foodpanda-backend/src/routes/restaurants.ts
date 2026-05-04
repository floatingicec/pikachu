import { Router, Request, Response } from 'express';
import { query, param, validationResult } from 'express-validator';
import { Restaurant, Category, MenuItem } from '../models';
import { optionalAuth, AuthRequest } from '../middleware/auth';

const router = Router();

router.get(
  '/',
  optionalAuth,
  [
    query('cuisine').optional().trim(),
    query('minPrice').optional().isInt({ min: 1, max: 4 }),
    query('isOpen').optional().isBoolean(),
    query('isFeatured').optional().isBoolean(),
    query('limit').optional().isInt({ min: 1, max: 100 }),
    query('offset').optional().isInt({ min: 0 }),
  ],
  async (req: Request, res: Response) => {
    try {
      const errors = validationResult(req);
      if (!errors.isEmpty()) {
        res.status(400).json({ errors: errors.array() });
        return;
      }

      const {
        cuisine,
        minPrice,
        isOpen,
        isFeatured,
        limit = 20,
        offset = 0,
      } = req.query;

      const where: any = {};
      if (cuisine) where.cuisineType = cuisine;
      if (minPrice) where.priceCategory = parseInt(minPrice as string);
      if (isOpen !== undefined) where.isOpen = isOpen === 'true';
      if (isFeatured !== undefined) where.isFeatured = isFeatured === 'true';

      const { count, rows } = await Restaurant.findAndCountAll({
        where,
        limit: parseInt(limit as string),
        offset: parseInt(offset as string),
        order: [['rating', 'DESC NULLS LAST']],
      });

      res.json({
        restaurants: rows,
        pagination: {
          total: count,
          limit: parseInt(limit as string),
          offset: parseInt(offset as string),
          hasMore: parseInt(offset as string) + rows.length < count,
        },
      });
    } catch (error) {
      console.error('Get restaurants error:', error);
      res.status(500).json({ message: 'Internal server error' });
    }
  }
);

router.get(
  '/:slug',
  optionalAuth,
  [param('slug').trim().notEmpty()],
  async (req: Request, res: Response) => {
    try {
      const errors = validationResult(req);
      if (!errors.isEmpty()) {
        res.status(400).json({ errors: errors.array() });
        return;
      }

      const restaurant = await Restaurant.findOne({
        where: { slug: req.params.slug },
      });

      if (!restaurant) {
        res.status(404).json({ message: 'Restaurant not found' });
        return;
      }

      const categories = await Category.findAll({
        where: { restaurantId: restaurant.id },
        order: [['displayOrder', 'ASC']],
      });

      const menuItems = await MenuItem.findAll({
        where: { restaurantId: restaurant.id },
        order: [['categoryId', 'ASC'], ['displayOrder', 'ASC']],
      });

      res.json({
        restaurant,
        categories,
        menuItems,
      });
    } catch (error) {
      console.error('Get restaurant error:', error);
      res.status(500).json({ message: 'Internal server error' });
    }
  }
);

router.get(
  '/:slug/menu',
  optionalAuth,
  [param('slug').trim().notEmpty()],
  async (req: Request, res: Response) => {
    try {
      const restaurant = await Restaurant.findOne({
        where: { slug: req.params.slug },
      });

      if (!restaurant) {
        res.status(404).json({ message: 'Restaurant not found' });
        return;
      }

      const categories = await Category.findAll({
        where: { restaurantId: restaurant.id },
        order: [['displayOrder', 'ASC']],
      });

      const menuItems = await MenuItem.findAll({
        where: { restaurantId: restaurant.id },
        order: [['categoryId', 'ASC'], ['displayOrder', 'ASC']],
      });

      const menuByCategory = categories.map((category) => ({
        category,
        items: menuItems.filter((item) => item.categoryId === category.id),
      }));

      res.json({ menu: menuByCategory });
    } catch (error) {
      console.error('Get menu error:', error);
      res.status(500).json({ message: 'Internal server error' });
    }
  }
);

export default router;
